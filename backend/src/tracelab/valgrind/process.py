"""Process plumbing shared by every Valgrind tool (Memcheck audit, Callgrind profile).

Valgrind runs in its own process group so a timeout stops the whole tree, and is
always reaped through ``terminate_process`` (zero zombies). Its output files are read
with a byte cap, and its log is cleaned of PID prefixes, sandbox paths and tool notices
before it reaches the wire.
"""

from __future__ import annotations

import re
import signal
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from tracelab.config import Settings
from tracelab.sandbox.limits import ProcessLimits, terminate_process
from tracelab.valgrind.text_summary import strip_pid_prefixes

TRUNCATION_MARKER = "\n[output truncated]"
VALGRIND_OUT_OF_MEMORY = "Valgrind's memory management: out of memory"
"""Valgrind's own fatal message when the tool exhausts its address-space limit."""
_VALGRIND_DEBUG_LINE_RE = re.compile(r"^--\d+:\d+:")


def valgrind_prlimit(settings: Settings) -> list[str]:
    """``prlimit`` prefix putting the inferior's limits on Valgrind before it starts."""
    return ProcessLimits(
        address_space_bytes=settings.valgrind_address_space_bytes,
        cpu_sec=settings.inferior_cpu_sec,
        extra_procs=settings.inferior_max_procs,
        max_file_bytes=settings.inferior_max_file_bytes,
    ).prlimit_argv()


def read_capped(path: Path, limit: int) -> str:
    """Read at most ``limit`` bytes of ``path`` as text, marking any truncation."""
    try:
        with path.open("rb") as handle:
            data = handle.read(limit + 1)
    except OSError:
        return ""
    text = data[:limit].decode("utf-8", errors="replace")
    return text + TRUNCATION_MARKER if len(data) > limit else text


def clean_valgrind_log(raw: str, workdir: Path, *, drop_prefixes: tuple[str, ...] = ()) -> str:
    """Valgrind's own messages without PID prefixes, sandbox paths or ``drop_prefixes`` lines."""
    lines = [
        line.replace(f"{workdir}/", "")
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
) -> ValgrindRun:
    """Run ``argv`` in a new process group, stop it after ``timeout`` seconds, reap it.

    ``grace`` is how long the group gets between SIGTERM and SIGKILL on timeout (a tool
    that dumps its results on SIGTERM needs time to write them). ``env`` replaces the
    inherited environment when given.
    """
    stdin_target = stdin or Path("/dev/null")
    with stdin_target.open("rb") as fin, stdout.open("wb") as fout, stderr.open("wb") as ferr:
        proc = subprocess.Popen(
            argv,
            cwd=workdir,
            stdin=fin,
            stdout=fout,
            stderr=ferr,
            env=env,
            start_new_session=True,
        )
    timed_out = False
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
    finally:
        terminate_process(proc, grace=grace)
    if timed_out or proc.returncode is None:
        return ValgrindRun(timed_out=timed_out, exit_code=None, signal=None)
    if proc.returncode < 0:
        return ValgrindRun(timed_out=False, exit_code=None, signal=signal_name(proc.returncode))
    return ValgrindRun(timed_out=False, exit_code=proc.returncode, signal=None)
