"""Non-blocking, tokenized GDB/MI transport.

Replaces ``pygdbmi.GdbController`` (which sleeps between reads) with a
``selectors`` loop over non-blocking pipes. Every command carries a numeric
token so results are matched exactly; console stream records are attributed to
the oldest command still awaiting its result (GDB answers strictly in order).
The wait loop ticks every ``poll_sec`` (default 1.5 ms) only to run the guard
callback (cancellation / deadlines); data is consumed as soon as it arrives.

Only ``pygdbmi.gdbmiparser`` is reused, for its MI grammar. Replies of TraceLab's GDB
extension (``<token>^done,json="..."``) skip it: one regex unescapes the c-string and
``json.loads`` decodes it (:func:`decode_json_record`).
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import selectors
import signal
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any

from pygdbmi.gdbmiparser import parse_response

from tracelab.gdb.errors import GdbProcessError, TraceTimeout
from tracelab.sandbox.limits import (
    ProcessLimits,
    apply_limits,
    kill_process_group,
    terminate_process,
)

logger = logging.getLogger(__name__)

Guard = Callable[[], None]
"""Called on every wait tick; raises to abort the wait (cancel, session timeout)."""

_READ_CHUNK = 1 << 16
_EXIT_GRACE_SEC = 0.3


_JSON_RECORD = re.compile(r'^(\d+)\^done,json="')
_C_ESCAPE = re.compile(r"\\([0-7]{1,3}|.)", re.DOTALL)
_C_SIMPLE = {
    '"': '"',
    "\\": "\\",
    "n": "\n",
    "t": "\t",
    "r": "\r",
    "a": "\a",
    "b": "\b",
    "f": "\f",
    "v": "\v",
    "e": "\x1b",
}
"""Every escape GDB's ``printchar`` writes, besides octal."""


def _unescape(match: re.Match[str]) -> str:
    code = match.group(1)
    if code[0] in "01234567":
        return chr(int(code, 8))
    simple = _C_SIMPLE.get(code)
    if simple is None:
        raise ValueError(f"unknown escape \\{code}")
    return simple


def unescape_c_string(text: str) -> str:
    """The text of an MI c-string body (without its quotes); ``ValueError`` if invalid."""
    if "\x00" in text:
        raise ValueError("NUL in reply")
    # Escapes pair backslashes left to right, as ``str.replace`` does: once every ``\\``
    # and ``\"`` is gone, a backslash left over starts some other escape.
    if "\\" not in text.replace("\\\\", "").replace('\\"', ""):
        return text.replace("\\\\", "\x00").replace('\\"', '"').replace("\x00", "\\")
    raw = _C_ESCAPE.sub(_unescape, text)
    if "\x00" in raw:
        raise ValueError("NUL in reply")
    if not raw.isascii():  # octal escapes stand for UTF-8 bytes
        raw = raw.encode("latin-1").decode("utf-8")
    return raw


def decode_json_record(line: str) -> tuple[int, Any] | None:
    r"""Decode ``<token>^done,json="<c-string>"``; ``None`` for any other record.

    The extension emits ASCII-only JSON, so GDB's c-string quoting adds only ``\\`` and
    ``\"``, which :func:`unescape_c_string` undoes with C-speed replacements. Any other
    escape GDB's ``printchar`` writes (``\n \t \r \a \b \f \v \e``, octal for UTF-8
    bytes) takes the full decoder. An unknown escape, a NUL, or a truncated or
    undecodable record is a :class:`GdbProcessError`: the channel to GDB is broken.
    """
    head = _JSON_RECORD.match(line)
    if head is None:
        return None
    body = line[head.end() :]
    if not body.endswith('"') or not _closed(body):
        raise GdbProcessError(f"truncated extension reply for token {head.group(1)}")
    try:
        return int(head.group(1)), json.loads(unescape_c_string(body[:-1]))
    except (ValueError, UnicodeError) as exc:
        raise GdbProcessError(
            f"malformed extension reply for token {head.group(1)}: {exc}"
        ) from exc


def _closed(body: str) -> bool:
    """Whether the final ``"`` of ``body`` is unescaped (an even run of backslashes)."""
    backslashes = len(body) - 1 - len(body[:-1].rstrip("\\"))
    return backslashes % 2 == 0


def mi_quote(text: str) -> str:
    """Quote ``text`` as an MI c-string argument."""
    escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return f'"{escaped}"'


@dataclass(slots=True)
class MiResult:
    token: int
    cls: str
    """``done``, ``running``, ``connected``, ``error`` or ``exit``."""
    payload: dict[str, Any] = field(default_factory=dict)
    console: list[str] = field(default_factory=list)
    json: Any | None = None
    """The decoded reply of an extension command (``payload`` is then empty)."""

    @property
    def ok(self) -> bool:
        return self.cls in {"done", "running", "connected"}

    @property
    def error_message(self) -> str:
        return str(self.payload.get("msg", "")) if self.cls == "error" else ""


class MiTransport:
    def __init__(
        self,
        argv: Sequence[str],
        *,
        cwd: Path,
        limits: ProcessLimits | None = None,
        poll_sec: float = 0.0015,
        guard: Guard | None = None,
    ) -> None:
        self._argv = list(argv)
        self._cwd = cwd
        self._limits = limits
        self._poll_sec = poll_sec
        self._guard = guard
        self._proc: subprocess.Popen[bytes] | None = None
        self._selector = selectors.DefaultSelector()
        self._aux_readers: dict[int, Callable[[], None]] = {}
        self._buffer = bytearray()
        """The incomplete last line read so far."""
        self._token = 0
        self._pending: deque[int] = deque()
        self._console: dict[int, list[str]] = {}
        self._results: dict[int, MiResult] = {}
        self._stops: deque[dict[str, Any]] = deque()
        self.inferior_pid: int | None = None
        self._threads_created = 0
        self._close_lock = threading.Lock()
        self._closed = False
        self._broken: GdbProcessError | None = None
        """Set once a reply could not be decoded: the lines after it were lost."""

    # ------------------------------------------------------------- lifecycle
    def start(self) -> None:
        try:
            self._proc = subprocess.Popen(
                self._argv,
                cwd=self._cwd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        except OSError as exc:
            raise GdbProcessError(f"cannot start gdb: {exc}") from exc
        if self._limits is not None:
            apply_limits(self._proc.pid, self._limits)
        stdin, stdout = self._pipes(self._proc)
        os.set_blocking(stdout.fileno(), False)
        os.set_blocking(stdin.fileno(), False)
        self._selector.register(stdout, selectors.EVENT_READ, None)

    @property
    def pid(self) -> int | None:
        return self._proc.pid if self._proc else None

    @property
    def alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None and not self._closed

    def add_reader(self, fd: int, callback: Callable[[], None]) -> None:
        """Drain an extra fd (the inferior's pty) whenever it becomes readable."""
        self._aux_readers[fd] = callback
        self._selector.register(fd, selectors.EVENT_READ, callback)

    def close(self) -> None:
        """Exit gdb, kill its group and the inferior's group, reap, close pipes."""
        with self._close_lock:
            if self._closed:
                return
            self._closed = True
        proc = self._proc
        if proc is None:
            self._selector.close()
            return
        if proc.poll() is None and proc.stdin is not None:
            with contextlib.suppress(OSError, ValueError):
                os.write(proc.stdin.fileno(), b"-gdb-exit\n")
            with contextlib.suppress(subprocess.TimeoutExpired):
                proc.wait(timeout=_EXIT_GRACE_SEC)
        terminate_process(proc)
        if self.inferior_pid:
            # A ptrace'd inferior survives its tracer's SIGKILL: kill its group too.
            kill_process_group(self.inferior_pid, signal.SIGKILL)
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(self.inferior_pid, signal.SIGKILL)
        for pipe in (proc.stdin, proc.stdout):
            if pipe is not None:
                with contextlib.suppress(OSError):
                    pipe.close()
        with contextlib.suppress(Exception):
            self._selector.close()

    # ------------------------------------------------------------- sending
    def send(self, command: str, timeout: float) -> int:
        return self.send_many([command], timeout)[0]

    def send_many(self, commands: Iterable[str], timeout: float) -> list[int]:
        """Write ``commands`` (one write); ``timeout`` bounds a wait on a full stdin pipe."""
        tokens: list[int] = []
        lines: list[str] = []
        for command in commands:
            self._token += 1
            tokens.append(self._token)
            self._pending.append(self._token)
            lines.append(f"{self._token}{command}\n")
        if lines:
            self._write("".join(lines).encode(), time.monotonic() + timeout)
        return tokens

    def _write(self, data: bytes, deadline: float) -> None:
        stdin, _ = self._pipes(self._require_proc())
        fd = stdin.fileno()
        view = memoryview(data)
        while view:
            try:
                written = os.write(fd, view)
                view = view[written:]
            except BlockingIOError:
                # gdb's stdout may be full: drain it so gdb can consume stdin. A gdb that
                # stopped reading altogether must still yield to cancel and deadlines.
                if self._guard is not None:
                    self._guard()
                if time.monotonic() >= deadline:
                    raise TraceTimeout("gdb stopped reading its commands") from None
                self.pump(self._poll_sec)
            except (BrokenPipeError, OSError) as exc:
                raise GdbProcessError("gdb closed its input pipe") from exc

    # ------------------------------------------------------------- receiving
    def pump(self, timeout: float) -> None:
        """Read whatever is available within ``timeout`` and dispatch records."""
        if self._broken is not None:
            raise GdbProcessError(
                f"the gdb channel is out of step after: {self._broken}"
            ) from self._broken
        _, stdout = self._pipes(self._require_proc())
        events = self._selector.select(timeout)
        for key, _ in events:
            if key.data is not None:
                key.data()
                continue
            try:
                chunk = os.read(stdout.fileno(), _READ_CHUNK)
            except BlockingIOError:
                continue
            if not chunk:
                raise GdbProcessError("gdb exited unexpectedly")
            self._receive(chunk)

    def _receive(self, chunk: bytes) -> None:
        """Buffer ``chunk`` and dispatch every line it completes.

        Only the new chunk is searched for a line break, and a line is copied out once
        complete, so a reply of megabytes on one line costs linear time.
        """
        end = chunk.rfind(b"\n")
        if end < 0:
            self._buffer += chunk
            return
        self._buffer += chunk[:end]
        complete = bytes(self._buffer)
        self._buffer = bytearray(chunk[end + 1 :])
        self._dispatch_lines(complete.split(b"\n"))

    def _dispatch_lines(self, lines: list[bytes]) -> None:
        for raw in lines:
            text = raw.decode("utf-8", errors="replace").rstrip("\r")
            if not text or text.startswith("(gdb)"):
                continue
            try:
                decoded = decode_json_record(text)
            except GdbProcessError as exc:
                self._broken = exc
                raise
            if decoded is not None:
                self._store_result(decoded[0], "done", {}, decoded[1])
                continue
            try:
                record = parse_response(text)
            except Exception:  # malformed line: never fatal
                logger.debug("unparsable MI line: %r", text)
                continue
            self._dispatch(record)

    def _dispatch(self, record: dict[str, Any]) -> None:
        kind = record.get("type")
        message = record.get("message")
        payload = record.get("payload")
        if kind == "result":
            token = record.get("token")
            if token is None:
                return
            self._store_result(
                int(token), str(message), payload if isinstance(payload, dict) else {}
            )
        elif kind == "notify":
            if message == "stopped":
                self._stops.append(payload if isinstance(payload, dict) else {})
            elif message == "thread-group-started" and isinstance(payload, dict):
                with contextlib.suppress(KeyError, TypeError, ValueError):
                    self.inferior_pid = int(payload["pid"])
            elif message == "thread-created":
                self._threads_created += 1
        elif kind == "console" and self._pending and isinstance(payload, str):
            self._console.setdefault(self._pending[0], []).append(payload)
        elif kind in {"output", "target", "log"}:
            logger.debug("gdb %s: %s", kind, payload)

    def _store_result(
        self, token: int, cls: str, payload: dict[str, Any], decoded: Any | None = None
    ) -> None:
        with contextlib.suppress(ValueError):
            self._pending.remove(token)
        self._results[token] = MiResult(
            token=token,
            cls=cls,
            payload=payload,
            console=self._console.pop(token, []),
            json=decoded,
        )

    @property
    def threads_spawned(self) -> bool:
        """The inferior started a thread besides its main one (sticky)."""
        return self._threads_created > 1

    # ------------------------------------------------------------- waiting
    def _tick(self, deadline: float, what: str) -> None:
        if self._guard is not None:
            self._guard()
        if time.monotonic() >= deadline:
            raise TraceTimeout(f"gdb did not answer {what} in time")
        self.pump(self._poll_sec)

    def wait_result(self, token: int, timeout: float) -> MiResult:
        deadline = time.monotonic() + timeout
        while token not in self._results:
            self._tick(deadline, f"command {token}")
        return self._results.pop(token)

    def wait_results(self, tokens: Sequence[int], timeout: float) -> list[MiResult]:
        deadline = time.monotonic() + timeout
        while any(tok not in self._results for tok in tokens):
            self._tick(deadline, f"{len(tokens)} batched commands")
        return [self._results.pop(tok) for tok in tokens]

    def wait_stop(self, timeout: float) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        while not self._stops:
            self._tick(deadline, "a stop event")
        return self._stops.popleft()

    def discard_stops(self) -> None:
        self._stops.clear()

    def command(self, command: str, timeout: float) -> MiResult:
        return self.wait_result(self.send(command, timeout), timeout)

    @staticmethod
    def _pipes(proc: subprocess.Popen[bytes]) -> tuple[IO[bytes], IO[bytes]]:
        if proc.stdin is None or proc.stdout is None:
            raise GdbProcessError("gdb pipes are not connected")
        return proc.stdin, proc.stdout

    def _require_proc(self) -> subprocess.Popen[bytes]:
        if self._proc is None or self._closed:
            raise GdbProcessError("gdb is not running")
        return self._proc
