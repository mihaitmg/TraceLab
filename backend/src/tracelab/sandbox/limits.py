"""Resource limits and deterministic teardown for gcc, gdb and valgrind children.

Every child is started in its own session (``start_new_session=True``) so its
whole process group can be signalled at once. Limits are applied from the parent
with ``prlimit(2)`` right after spawn instead of through ``preexec_fn``, which is
unsafe in a multi-threaded server. GDB launches the inferior only when it later
receives ``-exec-run``, so the inferior always inherits the limits.
"""

from __future__ import annotations

import contextlib
import os
import resource
import shutil
import signal
import subprocess
from dataclasses import dataclass

from tracelab.config import Settings


@dataclass(frozen=True, slots=True)
class ProcessLimits:
    address_space_bytes: int | None = None
    cpu_sec: int | None = None
    extra_procs: int | None = None
    """Fork budget on top of the processes the server's UID already owns."""
    max_file_bytes: int | None = None

    @classmethod
    def for_inferior(cls, settings: Settings) -> ProcessLimits:
        return cls(
            address_space_bytes=settings.inferior_address_space_bytes,
            cpu_sec=settings.inferior_cpu_sec,
            extra_procs=program_task_budget(settings),
            max_file_bytes=settings.inferior_max_file_bytes,
        )

    @classmethod
    def for_debugger(cls, settings: Settings) -> ProcessLimits:
        return cls(
            address_space_bytes=settings.debugger_address_space_bytes,
            cpu_sec=int(settings.session_timeout_sec) + settings.inferior_cpu_sec,
            extra_procs=program_task_budget(settings) + settings.debugger_extra_threads,
            max_file_bytes=settings.inferior_max_file_bytes,
        )

    def prlimit_argv(self, parent: int = 0) -> list[str]:
        """``prlimit`` command prefix enforcing these limits on an exec'd program.

        ``parent`` is the pid that will start it (0: this process). Its hard process limit
        caps the program's: ``prlimit`` may not raise one, and would refuse to run it.
        """
        argv = ["prlimit", "--core=0"]
        if self.address_space_bytes:
            argv.append(f"--as={self.address_space_bytes}")
        if self.cpu_sec:
            argv.append(f"--cpu={self.cpu_sec}")
        if self.max_file_bytes:
            argv.append(f"--fsize={self.max_file_bytes}")
        if self.extra_procs:
            tasks = _uid_task_count() + self.extra_procs
            ceiling = _hard_process_limit(parent)
            argv.append(f"--nproc={tasks if ceiling is None else min(tasks, ceiling)}")
        argv.append("--")
        return argv


def program_task_budget(settings: Settings) -> int:
    """Tasks a submitted program may add: its own, plus a reserve for every other session
    slot, whose GDB and program may start after this one's limit was computed."""
    neighbours = settings.max_concurrent_sessions - 1
    return settings.inferior_max_procs + neighbours * settings.session_task_reserve


def prlimit_available() -> bool:
    """``prlimit(1)`` can wrap the inferior (the image always ships it)."""
    return shutil.which("prlimit") is not None


def inferior_address_space_bytes(settings: Settings) -> int:
    """The address-space limit the traced program actually runs under.

    Without ``prlimit`` the program inherits the debugger's looser limit.
    """
    if prlimit_available():
        return settings.inferior_address_space_bytes
    return settings.debugger_address_space_bytes


def _uid_task_count() -> int:
    """Tasks (threads) owned by this UID: what ``RLIMIT_NPROC`` actually counts."""
    uid = os.getuid()
    count = 0
    try:
        entries = os.scandir("/proc")
    except OSError:
        return 0
    with entries:
        for entry in entries:
            if not entry.name.isdigit():
                continue
            with contextlib.suppress(OSError):
                if entry.stat().st_uid == uid:
                    count += len(os.listdir(f"/proc/{entry.name}/task"))
    return count


def _hard_process_limit(pid: int) -> int | None:
    """The hard ``RLIMIT_NPROC`` of ``pid``, or ``None`` when unlimited or already gone."""
    try:
        _, hard = resource.prlimit(pid, resource.RLIMIT_NPROC)
    except ProcessLookupError:
        return None
    return None if hard == resource.RLIM_INFINITY else hard


def _clamp(pid: int, which: int, value: int) -> None:
    _, hard = resource.prlimit(pid, which)
    if hard != resource.RLIM_INFINITY:
        value = min(value, hard)
    resource.prlimit(pid, which, (value, value))


def apply_limits(pid: int, limits: ProcessLimits) -> None:
    """Apply ``limits`` to a freshly spawned child (best effort if it already exited)."""
    try:
        resource.prlimit(pid, resource.RLIMIT_CORE, (0, 0))
        if limits.address_space_bytes:
            _clamp(pid, resource.RLIMIT_AS, limits.address_space_bytes)
        if limits.cpu_sec:
            _clamp(pid, resource.RLIMIT_CPU, limits.cpu_sec)
        if limits.max_file_bytes:
            _clamp(pid, resource.RLIMIT_FSIZE, limits.max_file_bytes)
        if limits.extra_procs:
            _clamp(pid, resource.RLIMIT_NPROC, _uid_task_count() + limits.extra_procs)
    except ProcessLookupError:
        pass


def kill_process_group(pgid: int, sig: int = signal.SIGKILL) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pgid, sig)


def terminate_process(
    proc: subprocess.Popen[bytes] | subprocess.Popen[str], grace: float = 0.5
) -> None:
    """SIGTERM the child's group, escalate to SIGKILL, and always reap the child."""
    if proc.poll() is None:
        kill_process_group(proc.pid, signal.SIGTERM)
        try:
            proc.wait(timeout=grace)
        except subprocess.TimeoutExpired:
            kill_process_group(proc.pid, signal.SIGKILL)
            proc.wait()
    # Grandchildren may outlive the leader: sweep the group regardless.
    kill_process_group(proc.pid, signal.SIGKILL)
