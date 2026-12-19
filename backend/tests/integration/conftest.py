from __future__ import annotations

import contextlib
import ctypes
import os
import shutil
import sys
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.scope_filter import ScopeFilter
from tracelab.config import Settings
from tracelab.contracts.protocol import TraceMode
from tracelab.dwarf.symbols import DwarfSymbolLines
from tracelab.gdb.frames import FrameInspector, FrameSnapshot
from tracelab.gdb.session import GdbSession, StopEvent
from tracelab.gdb.stepper import Stepper
from tracelab.sandbox.compiler import SOURCE_NAME, compile_c
from tracelab.sandbox.workspace import session_workspace

FIXTURES = Path(__file__).parent.parent / "fixtures" / "c"

if not all(shutil.which(tool) for tool in ("gcc", "gdb")):
    pytest.skip("gcc and gdb are required", allow_module_level=True)


def fixture_source(name: str) -> str:
    return (FIXTURES / name).read_text()


@dataclass
class TraceRun:
    steps: list[tuple[str, int]] = field(default_factory=list)
    frames: list[FrameSnapshot] = field(default_factory=list)
    output: str = ""
    termination: StopEvent | None = None
    gdb_pid: int | None = None
    inferior_pid: int | None = None
    error: BaseException | None = None

    @property
    def lines(self) -> list[int]:
        return [line for _, line in self.steps]


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        workspace_root=tmp_path / "workspace",
        session_timeout_sec=30.0,
        step_inactivity_timeout_sec=3.0,
    )


def run_trace(
    code: str,
    settings: Settings,
    *,
    mode: TraceMode = "into",
    stdin: str | None = None,
    cancel_event: threading.Event | None = None,
    cancel_after_steps: int | None = None,
) -> TraceRun:
    run = TraceRun()
    with session_workspace(settings.workspace_root) as workdir:
        compiled = compile_c(code, workdir, settings)
        assert compiled.ok, compiled.diagnostics
        stdin_path = None
        if stdin is not None:
            stdin_path = workdir / "stdin.txt"
            stdin_path.write_text(stdin)
        source = CSourceIndex(code)
        session = GdbSession(
            compiled.binary_path, settings, stdin_path=stdin_path, cancel_event=cancel_event
        )
        scopes = ScopeFilter(source, DwarfSymbolLines(session))
        frames = FrameInspector(
            session,
            source,
            scopes,
            SOURCE_NAME,
            max_frames=settings.max_stack_frames,
        )
        stepper = Stepper(
            session,
            source,
            scopes,
            source_name=SOURCE_NAME,
            mode=mode,
            max_steps=settings.max_steps,
        )
        try:
            with session:
                first_stop = session.start()
                run.gdb_pid = session.transport.pid
                run.inferior_pid = session.inferior_pid
                alive = stepper.begin(first_stop)
                while alive and stepper.location is not None:
                    loc = stepper.location
                    run.steps.append((loc.func, loc.line))
                    snapshot = frames.collect(loc)
                    run.frames.append(snapshot)
                    run.output += session.take_program_output()
                    if cancel_after_steps is not None and len(run.steps) >= cancel_after_steps:
                        assert cancel_event is not None
                        cancel_event.set()
                    alive = stepper.step(snapshot.depth)
                # Like TraceEngine: a trace that ends by stepping into the C runtime
                # (glibc built with debug info, e.g. libc6-dbg) still has to run to exit.
                final = stepper.termination
                if final is None or not final.terminal:
                    final = session.run_to_exit()
                run.termination = final
                run.output += session.take_program_output()
        except Exception as exc:
            run.error = exc
        if run.termination is None:
            run.termination = stepper.termination
    return run


PR_SET_CHILD_SUBREAPER = 36
PR_GET_CHILD_SUBREAPER = 37


def _prctl(option: int, arg: int) -> None:
    prctl = ctypes.CDLL(None, use_errno=True).prctl
    # int prctl(int option, unsigned long arg2, ...): pass every argument at full width.
    prctl.argtypes = (ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong)
    prctl.restype = ctypes.c_int
    if prctl(option, arg, 0, 0, 0) != 0:
        errno = ctypes.get_errno()
        raise OSError(errno, f"prctl({option}) failed: {os.strerror(errno)}")


def is_child_subreaper() -> bool:
    flag = ctypes.c_int(0)
    _prctl(PR_GET_CHILD_SUBREAPER, ctypes.addressof(flag))
    return bool(flag.value)


@pytest.fixture(scope="package", autouse=True)
def child_subreaper() -> Iterator[None]:
    """Adopt every orphaned descendant while the integration tests run.

    A process whose parent dies (a program GDB was tracing when GDB was killed, a
    valgrind child) is reparented to the nearest subreaper, else to PID 1. Without this
    an orphan escapes the leak checks when PID 1 is an init (tini) and turns into an
    unreaped zombie when PID 1 is pytest itself. As the subreaper, this process sees every
    leftover, live or dead, as a direct child, whatever its own PID is.
    """
    if sys.platform != "linux":
        yield
        return
    _prctl(PR_SET_CHILD_SUBREAPER, 1)
    try:
        yield
    finally:
        reap_orphan_zombies()
        _prctl(PR_SET_CHILD_SUBREAPER, 0)


def _stat(pid: int) -> tuple[str, int] | None:
    """``(state, ppid)`` of ``pid``, or ``None`` once it is gone."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return None
    fields = stat.rsplit(")", 1)[1].split()
    return fields[0], int(fields[1])


def _children_of(pid: int) -> list[tuple[int, str]]:
    children = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        stat = _stat(int(entry.name))
        if stat is not None and stat[1] == pid:
            children.append((int(entry.name), stat[0]))
    return children


def reap_orphan_zombies() -> None:
    """Reap the dead children of this process.

    Only called once a test's subprocesses are all waited for, so every zombie left is an
    orphan adopted from a dead parent: nothing else would ever reap it.
    """
    for pid, state in _children_of(os.getpid()):
        if state == "Z":
            with contextlib.suppress(ChildProcessError):
                os.waitpid(pid, os.WNOHANG)


def live_children() -> list[int]:
    """Children of this process that are still running, after reaping the dead ones."""
    reap_orphan_zombies()
    return [pid for pid, state in _children_of(os.getpid()) if state != "Z"]


def _process_exists(pid: int) -> bool:
    stat = _stat(pid)
    return stat is not None and stat[0] != "Z"


def assert_no_leftover_processes(run: TraceRun, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    pids = [p for p in (run.gdb_pid, run.inferior_pid) if p]
    while time.monotonic() < deadline:
        alive = [p for p in pids if _process_exists(p)]
        if not alive and not live_children():
            return
        time.sleep(0.05)
    raise AssertionError(
        f"leftover processes: tracked={[p for p in pids if _process_exists(p)]} "
        f"children={live_children()}"
    )


@pytest.fixture
def no_leftovers() -> Iterator[None]:
    yield
    assert not live_children(), "test left child processes behind"
