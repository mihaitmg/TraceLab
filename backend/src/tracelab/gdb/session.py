"""One GDB process driving one compiled inferior.

Owns the MI transport, the inferior's pty, and the session budgets (client
cancellation, total session time, per-command inactivity). The selected stack
frame is never changed: every query runs against frame 0, so ``-exec-next`` and
``-exec-finish`` always act on the frame the program is actually stopped in.
"""

from __future__ import annotations

import logging
import shlex
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tracelab.config import Settings
from tracelab.gdb.errors import GdbProcessError, TraceCancelled, TraceTimeout
from tracelab.gdb.ext import EXTENSION_PATH, PROTOCOL
from tracelab.gdb.extension import GdbExtension
from tracelab.gdb.inferior_tty import InferiorTerminal
from tracelab.gdb.mi_transport import MiResult, MiTransport, mi_quote
from tracelab.sandbox.limits import ProcessLimits, prlimit_available

logger = logging.getLogger(__name__)

MAX_PROGRAM_OUTPUT_BYTES = 1 << 20
_NOT_RUNNING_MARKERS = ("not being run", "No registers", "No stack", "has no process")
EXIT_REASONS = frozenset({"exited-normally", "exited", "exited-signalled"})
BENIGN_SIGNALS = frozenset({"SIGTRAP", "0", ""})
REQUIRED_SETUP = (
    "-break-insert",
    "-inferior-tty-set",
    "-gdb-set environment",
    "-gdb-set may-call-functions",
    "-gdb-set disable-randomization",
    "-gdb-set exec-wrapper",  # the program's prlimit caps
    "-exec-arguments",  # the stdin redirection
)
"""Setup commands whose ``^error`` aborts the session: running without them is unsafe
or wrong. The rest only tune GDB's output."""


@dataclass(frozen=True, slots=True)
class StopLocation:
    func: str
    file: str
    """Base name of the source file (``target.c``), or ``""`` without line info."""
    fullname: str
    line: int


def frame_location(frame: object) -> StopLocation | None:
    """The location of one MI frame tuple (``{func, file, fullname, line}``)."""
    if not isinstance(frame, dict):
        return None
    file_raw = str(frame.get("file") or frame.get("fullname") or "")
    try:
        line = int(frame.get("line", 0) or 0)
    except (TypeError, ValueError):
        line = 0
    return StopLocation(
        func=str(frame.get("func") or ""),
        file=Path(file_raw).name if file_raw else "",
        fullname=str(frame.get("fullname") or ""),
        line=line,
    )


@dataclass(frozen=True, slots=True)
class StopEvent:
    reason: str
    location: StopLocation | None = None
    signal_name: str = ""
    signal_meaning: str = ""
    exit_code: int | None = None
    error: str = ""
    return_value: str = ""
    """What the finished function returned (``-exec-finish``), as GDB prints it."""

    @property
    def exited(self) -> bool:
        return self.reason in EXIT_REASONS

    @property
    def crashed(self) -> bool:
        return self.reason == "exited-signalled" or (
            self.reason == "signal-received" and self.signal_name not in BENIGN_SIGNALS
        )

    @property
    def not_running(self) -> bool:
        return self.reason == "error" and any(m in self.error for m in _NOT_RUNNING_MARKERS)

    @property
    def terminal(self) -> bool:
        return self.exited or self.crashed or self.not_running

    @classmethod
    def from_mi(cls, payload: dict[str, Any]) -> StopEvent:
        location = frame_location(payload.get("frame"))
        exit_code: int | None = None
        if "exit-code" in payload:
            try:
                exit_code = int(str(payload["exit-code"]), 8)
            except ValueError:
                exit_code = None
        elif payload.get("reason") == "exited-normally":
            exit_code = 0
        return cls(
            reason=str(payload.get("reason", "")),
            location=location,
            signal_name=str(payload.get("signal-name", "")),
            signal_meaning=str(payload.get("signal-meaning", "")),
            exit_code=exit_code,
            return_value=str(payload.get("return-value", "")),
        )


class GdbSession:
    def __init__(
        self,
        binary_path: Path,
        settings: Settings,
        *,
        stdin_path: Path | None = None,
        cancel_event: threading.Event | None = None,
        environment: Mapping[str, str] | None = None,
        spill_journal: bool = False,
    ) -> None:
        self.spill_journal = spill_journal
        """Arm the extension's journal lap spill before the program runs."""
        self.journal_armed = False
        self.environment = dict(environment or {})
        for key, value in self.environment.items():
            if not key.isidentifier() or "\n" in value or "\r" in value:
                raise ValueError(f"invalid inferior environment entry {key!r}")
        self.binary_path = binary_path
        self.settings = settings
        self.stdin_path = stdin_path
        self.cancel_event = cancel_event or threading.Event()
        self._deadline = float("inf")
        self.last_stop: StopEvent | None = None
        self.terminal = InferiorTerminal(MAX_PROGRAM_OUTPUT_BYTES)
        transport: MiTransport | None = None
        try:
            transport = MiTransport(
                # Auto-load off: a binary's .debug_gdb_scripts section must never run in GDB.
                [
                    *("gdb", "--nx", "--quiet", "-iex", "set auto-load off"),
                    *("--interpreter=mi3", str(binary_path)),
                ],
                cwd=binary_path.parent,
                limits=ProcessLimits.for_debugger(settings),
                poll_sec=settings.pipe_poll_sec,
                guard=self.check_budget,
            )
            self.transport = transport
            self.extension = GdbExtension(self)
        except BaseException:
            # Not entered as a context manager yet: release the pty and the selector here.
            if transport is not None:
                transport.close()
            self.terminal.close()
            raise

    # ------------------------------------------------------------- budget
    def check_budget(self) -> None:
        if self.cancel_event.is_set():
            raise TraceCancelled("trace cancelled by client")
        if time.monotonic() > self._deadline:
            raise TraceTimeout(
                f"trace exceeded the {self.settings.session_timeout_sec:g}s session limit"
            )

    @property
    def inferior_pid(self) -> int | None:
        return self.transport.inferior_pid

    @property
    def threads_spawned(self) -> bool:
        """The program started a second thread (GDB's ``=thread-created``)."""
        return self.transport.threads_spawned

    # ------------------------------------------------------------- lifecycle
    def start(self) -> StopEvent:
        """Launch gdb, configure it, and run the inferior to the top of ``main``."""
        self._deadline = time.monotonic() + self.settings.session_timeout_sec
        self.transport.start()
        self.transport.add_reader(self.terminal.fd, self.terminal.drain)
        stdin = self.stdin_path if self.stdin_path is not None else Path("/dev/null")
        setup = self.setup_commands(stdin)
        results = self.commands(setup)
        for command, result in zip(setup, results, strict=True):
            if result.ok:
                continue
            if command == self._load_extension_command():
                reported = "GDB Python extension unavailable"
            elif required := next((n for n in REQUIRED_SETUP if command.startswith(n)), None):
                reported = f"{required} failed"
            else:
                continue
            # The setting only: its value and GDB's reply may name a workspace path or the
            # pty, so the reply stays in the server log.
            logger.error("%s: %s", reported, result.error_message)
            raise GdbProcessError(reported)
        self._handshake()
        if self.spill_journal:
            self.journal_armed = self.extension.journal_arm(
                self.settings.alloc_journal_capacity, self.settings.alloc_journal_spill_max_records
            )
        return self.execute("-exec-run")

    @staticmethod
    def _load_extension_command() -> str:
        # Read at call time so tests can point the session at another file.
        return f"-interpreter-exec console {mi_quote(f'source {EXTENSION_PATH}')}"

    def _handshake(self) -> None:
        try:
            info = self.extension.hello()
        except GdbProcessError as exc:
            raise GdbProcessError(f"GDB Python extension unavailable: {exc}") from exc
        if info.protocol != PROTOCOL:
            raise GdbProcessError(
                f"GDB Python extension unavailable: protocol {info.protocol}, expected {PROTOCOL}"
            )

    def setup_commands(self, stdin: Path) -> list[str]:
        """The configuration batch sent before ``-exec-run``."""
        return [
            "-gdb-set confirm off",
            "-gdb-set pagination off",
            "-gdb-set width 0",
            "-gdb-set height 0",
            "-gdb-set debuginfod enabled off",
            "-gdb-set disable-randomization on",
            "-gdb-set step-mode off",
            # Inspecting a stop must never run the program's own code.
            "-gdb-set may-call-functions off",
            "-gdb-set print pretty off",
            "-gdb-set print address on",
            "-gdb-set print symbol off",
            f"-gdb-set print elements {self.settings.max_array_elements}",
            "-gdb-set print repeats unlimited",
            f"-inferior-tty-set {self.terminal.path}",
            *self._exec_wrapper(),
            # The inferior inherits these (the allocator journal path, for instance).
            *(f"-gdb-set environment {key}={value}" for key, value in self.environment.items()),
            # Always redirect stdin: an unredirected read would block on the pty.
            f"-exec-arguments < {shlex.quote(str(stdin))}",
            self._load_extension_command(),
            "-break-insert -t main",
        ]

    def _exec_wrapper(self) -> list[str]:
        """Strict inferior rlimits, applied by ``prlimit`` as gdb execs the program."""
        if not prlimit_available():
            logger.warning("prlimit not found: inferior inherits the debugger's limits")
            return []
        argv = ProcessLimits.for_inferior(self.settings).prlimit_argv(self.transport.pid or 0)
        return [f"-gdb-set exec-wrapper {' '.join(argv)}"]

    def close(self) -> None:
        try:
            self.transport.close()
        finally:
            self.terminal.close()

    def __enter__(self) -> GdbSession:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    # ------------------------------------------------------------- commands
    def command(self, command: str) -> MiResult:
        return self.transport.command(command, self.settings.step_inactivity_timeout_sec)

    def commands(self, commands: Sequence[str]) -> list[MiResult]:
        if not commands:
            return []
        limit = self.settings.step_inactivity_timeout_sec
        return self.transport.wait_results(self.transport.send_many(commands, limit), limit)

    def caller_location(self) -> StopLocation | None:
        """Where the selected frame returns to (frame 1), read without selecting it."""
        result = self.command("-stack-list-frames 1 1")
        stack = result.payload.get("stack") if result.ok else None
        if not isinstance(stack, list) or not stack:
            return None
        entry = stack[0]
        return frame_location(entry.get("frame", entry) if isinstance(entry, dict) else None)

    def console(self, command: str) -> list[str]:
        """Run a CLI command through MI and return its console output lines."""
        result = self.command(f"-interpreter-exec console {mi_quote(command)}")
        return result.console if result.ok else []

    def execute(self, command: str) -> StopEvent:
        """Run an execution command (step/next/finish/run) and wait for the stop."""
        self.transport.discard_stops()
        result = self.command(command)
        if result.cls == "error":
            stop = StopEvent(reason="error", error=result.error_message)
        else:
            limit = self.settings.step_inactivity_timeout_sec
            try:
                payload = self.transport.wait_stop(limit)
            except TraceTimeout as exc:
                if self.cancel_event.is_set() or time.monotonic() > self._deadline:
                    raise
                raise TraceTimeout(
                    f"a single step ran longer than {limit:g}s "
                    "(an infinite loop on one line, or a call that never returns)"
                ) from exc
            stop = StopEvent.from_mi(payload)
        self.last_stop = stop
        return stop

    def continue_until(self, command: str, waiting_for: str) -> StopEvent:
        """Run ``command`` natively until the program stops, bounded only by the session
        deadline (not the per-step timeout); a timeout names ``waiting_for``."""
        self.transport.discard_stops()
        result = self.command(command)
        if result.cls == "error":
            stop = StopEvent(reason="error", error=result.error_message)
        else:
            try:
                payload = self.transport.wait_stop(max(0.0, self._deadline - time.monotonic()))
            except TraceTimeout as exc:
                if self.cancel_event.is_set():
                    raise
                raise TraceTimeout(
                    f"{waiting_for} within the {self.settings.session_timeout_sec:g}s session limit"
                ) from exc
            stop = StopEvent.from_mi(payload)
        self.last_stop = stop
        return stop

    def take_program_output(self, *, final: bool = False) -> str:
        """Program output since the previous call; ``final`` once the program is done."""
        return self.terminal.take(final=final)

    def run_to_exit(self) -> StopEvent | None:
        """Let the program finish (flushing its output) after the trace ends."""
        if self.last_stop is not None and self.last_stop.terminal:
            return self.last_stop
        try:
            self.transport.command("-break-delete", self.settings.step_inactivity_timeout_sec)
            return self.execute("-exec-continue")
        except (TraceTimeout, GdbProcessError):
            return None
