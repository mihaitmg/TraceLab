"""Process plumbing shared by every Valgrind tool (Memcheck audit, Callgrind profile).

Valgrind runs in its own process group so a timeout or a cancellation stops the whole
tree, and is always reaped through ``terminate_process`` (zero zombies). Its limits are
in place before the first instruction when ``prlimit(1)`` wraps it, and applied right
after spawn otherwise. Its output files are read with a byte cap, and its log is
cleaned of PID prefixes, sandbox paths and tool notices before it reaches the wire.
"""

from __future__ import annotations

import logging
import re
import signal
import subprocess
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from tracelab.config import Settings
from tracelab.sandbox.limits import (
    ProcessLimits,
    apply_limits,
    prlimit_available,
    terminate_process,
)
from tracelab.valgrind.text_summary import strip_pid_prefixes

logger = logging.getLogger(__name__)

TRUNCATION_MARKER = "\n[output truncated]"
VALGRIND_OUT_OF_MEMORY = "Valgrind's memory management: out of memory"
"""Valgrind's own fatal message when the tool exhausts its address-space limit."""
_VALGRIND_DEBUG_LINE_RE = re.compile(r"^--\d+:\d+:")
POLL_SEC = 0.05
"""How often a running tool checks for cancellation."""
CANCEL_GRACE_SEC = 0.5
"""SIGTERM-to-SIGKILL grace on cancellation: nobody reads a cancelled tool's output."""


def valgrind_limits(settings: Settings) -> ProcessLimits:
    """The inferior's limits, with Valgrind's larger address space (shadow memory)."""
    return ProcessLimits(
        address_space_bytes=settings.valgrind_address_space_bytes,
        cpu_sec=settings.inferior_cpu_sec,
        extra_procs=settings.inferior_max_procs,
        max_file_bytes=settings.inferior_max_file_bytes,
    )


def read_capped(path: Path, limit: int) -> str:
    """Read at most ``limit`` bytes of ``path`` as text, marking any truncation."""
    try:
        with path.open("rb") as handle:
            data = handle.read(limit + 1)
    except OSError:
        return ""
    text = data[:limit].decode("utf-8", errors="replace")
    return text + TRUNCATION_MARKER if len(data) > limit else text


def read_whole_lines(path: Path, limit: int) -> str:
    """``path``, capped at ``limit`` bytes, up to its last newline. Valgrind ends every
    line of its Callgrind-format files with one, so a line cut by the cap, by the
    file-size limit (which stops the file at exactly ``limit`` bytes) or by SIGKILL
    mid-write is dropped, and a cut number is never read as a smaller one."""
    text = read_capped(path, limit).removesuffix(TRUNCATION_MARKER)
    return text[: text.rfind("\n") + 1]


def clean_valgrind_log(raw: str, workdir: Path, *, drop_prefixes: tuple[str, ...] = ()) -> str:
    """Valgrind's own messages without PID prefixes, sandbox paths or ``drop_prefixes`` lines."""
    lines = [
        line.replace(f"{workdir}/", "").replace(str(workdir), ".")
        for line in strip_pid_prefixes(raw).splitlines()
        if not line.startswith(drop_prefixes)
    ]
    return "\n".join(lines).strip()


def program_stderr(raw: str) -> str:
    """The program's stderr without Valgrind's internal ``--pid:tid:`` debug lines: the
    address-space dump it writes there when it runs out of memory names sandbox paths."""
    return "".join(
        line for line in raw.splitlines(keepends=True) if not _VALGRIND_DEBUG_LINE_RE.match(line)
    )


def signal_name(returncode: int) -> str:
    """The name of the signal behind a negative ``Popen.returncode``."""
    try:
        return signal.Signals(-returncode).name
    except ValueError:
        return f"SIG{-returncode}"


@dataclass(frozen=True, slots=True)
class ValgrindRun:
    timed_out: bool
    exit_code: int | None
    signal: str | None
    cancelled: bool = False


def run_valgrind(
    argv: list[str],
    workdir: Path,
    stdin: Path | None,
    stdout: Path,
    stderr: Path,
    *,
    timeout: float,
    grace: float = 0.5,
    env: Mapping[str, str] | None = None,
    limits: ProcessLimits | None = None,
    cancel_event: threading.Event | None = None,
) -> ValgrindRun:
    """Run ``argv`` in a new process group, stop it after ``timeout`` seconds or once
    ``cancel_event`` is set, and reap it.

    ``grace`` is how long the group gets between SIGTERM and SIGKILL on timeout (a tool
    that dumps its results on SIGTERM needs time to write them); a cancelled run gets
    only :data:`CANCEL_GRACE_SEC`. ``env`` replaces the inherited environment when
    given. ``limits`` are put on the process by ``prlimit(1)`` before it starts or, when
    the host has no ``prlimit``, right after spawn.
    """
    if cancel_event is not None and cancel_event.is_set():
        return ValgrindRun(timed_out=False, exit_code=None, signal=None, cancelled=True)
    prefix: list[str] = []
    late_limits: ProcessLimits | None = None
    if limits is not None and prlimit_available():
        prefix = limits.prlimit_argv()
    elif limits is not None:
        logger.warning("prlimit not found: Valgrind limits are applied after spawn")
        late_limits = limits
    stdin_target = stdin or Path("/dev/null")
    with stdin_target.open("rb") as fin, stdout.open("wb") as fout, stderr.open("wb") as ferr:
        proc = subprocess.Popen(
            [*prefix, *argv],
            cwd=workdir,
            stdin=fin,
            stdout=fout,
            stderr=ferr,
            env=env,
            start_new_session=True,
        )
    timed_out = cancelled = False
    try:
        if late_limits is not None:
            apply_limits(proc.pid, late_limits)
        timed_out, cancelled = _wait(proc, timeout, cancel_event)
    finally:
        terminate_process(proc, grace=CANCEL_GRACE_SEC if cancelled else grace)
    if cancelled:
        return ValgrindRun(timed_out=False, exit_code=None, signal=None, cancelled=True)
    if timed_out or proc.returncode is None:
        return ValgrindRun(timed_out=timed_out, exit_code=None, signal=None)
    if proc.returncode < 0:
        return ValgrindRun(timed_out=False, exit_code=None, signal=signal_name(proc.returncode))
    return ValgrindRun(timed_out=False, exit_code=proc.returncode, signal=None)


def _wait(
    proc: subprocess.Popen[bytes], timeout: float, cancel_event: threading.Event | None
) -> tuple[bool, bool]:
    """Wait for ``proc`` to exit: ``(timed_out, cancelled)``."""
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return True, False
        try:
            proc.wait(timeout=min(POLL_SEC, remaining) if cancel_event else remaining)
            return False, False
        except subprocess.TimeoutExpired:
            if cancel_event is not None and cancel_event.is_set():
                return False, True
