from __future__ import annotations

import os
import shutil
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
        scopes = ScopeFilter(
            source, DwarfSymbolLines(session, extension_reads=settings.gdb_extension_reads)
        )
        frames = FrameInspector(
            session,
            source,
            scopes,
            SOURCE_NAME,
            extension_reads=settings.gdb_extension_reads,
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
                alive = stepper.begin(first_stop)
                run.inferior_pid = session.inferior_pid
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


def _children_of(pid: int) -> list[int]:
    children = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            stat = (entry / "stat").read_text()
        except OSError:
            continue
        fields = stat.rsplit(")", 1)[1].split()
        if int(fields[1]) == pid:
            children.append(int(entry.name))
    return children


def _process_exists(pid: int) -> bool:
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except OSError:
        return False
    return state != "Z"


def assert_no_leftover_processes(run: TraceRun, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    pids = [p for p in (run.gdb_pid, run.inferior_pid) if p]
    while time.monotonic() < deadline:
        alive = [p for p in pids if _process_exists(p)]
        if not alive and not _children_of(os.getpid()):
            return
        time.sleep(0.05)
    raise AssertionError(
        f"leftover processes: tracked={[p for p in pids if _process_exists(p)]} "
        f"children={_children_of(os.getpid())}"
    )


@pytest.fixture
def no_leftovers() -> Iterator[None]:
    yield
    assert not _children_of(os.getpid()), "test left child processes behind"
