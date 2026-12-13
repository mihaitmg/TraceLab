"""The address-space and process limits the traced program really runs under."""

from __future__ import annotations

import os
import resource
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from tracelab.config import Settings
from tracelab.gdb.session import GdbSession
from tracelab.sandbox.limits import ProcessLimits, inferior_address_space_bytes
from tracelab.valgrind.process import valgrind_limits

OWNED_TASKS = 10


@pytest.fixture
def settings() -> Settings:
    return Settings(workspace_root=Path("/nonexistent"))


def test_inferior_runs_under_its_own_limit_with_prlimit(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("tracelab.sandbox.limits.shutil.which", lambda name: f"/usr/bin/{name}")
    assert inferior_address_space_bytes(settings) == settings.inferior_address_space_bytes


def test_inferior_inherits_the_debugger_limit_without_prlimit(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("tracelab.sandbox.limits.shutil.which", lambda _name: None)
    assert inferior_address_space_bytes(settings) == settings.debugger_address_space_bytes


def _nproc(argv: list[str]) -> int:
    return int(next(a for a in argv if a.startswith("--nproc=")).removeprefix("--nproc="))


@pytest.fixture
def owned_tasks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("tracelab.sandbox.limits._uid_task_count", lambda: OWNED_TASKS)


@pytest.fixture
def child() -> Iterator[subprocess.Popen[bytes]]:
    proc = subprocess.Popen(["sleep", "30"])
    yield proc
    proc.kill()
    proc.wait()


@pytest.mark.parametrize(("sessions", "reserved"), [(1, 0), (2, 24), (4, 72)])
def test_process_budgets_reserve_tasks_for_every_other_session(
    owned_tasks: None, sessions: int, reserved: int
) -> None:
    settings = Settings(max_concurrent_sessions=sessions)
    own = settings.inferior_max_procs + reserved
    assert _nproc(ProcessLimits.for_inferior(settings).prlimit_argv()) == OWNED_TASKS + own
    assert _nproc(valgrind_limits(settings).prlimit_argv()) == OWNED_TASKS + own
    assert ProcessLimits.for_debugger(settings).extra_procs == own + settings.debugger_extra_threads


def test_the_reserve_is_configurable(owned_tasks: None) -> None:
    settings = Settings(max_concurrent_sessions=3, session_task_reserve=5)
    assert ProcessLimits.for_inferior(settings).extra_procs == settings.inferior_max_procs + 10


def test_a_process_limit_never_exceeds_the_hard_limit_of_its_parent(
    owned_tasks: None, child: subprocess.Popen[bytes]
) -> None:
    _, hard = resource.prlimit(child.pid, resource.RLIMIT_NPROC)
    lowered = 50 if hard == resource.RLIM_INFINITY else min(50, hard)
    resource.prlimit(child.pid, resource.RLIMIT_NPROC, (lowered, lowered))
    limits = ProcessLimits(extra_procs=1000)
    assert _nproc(limits.prlimit_argv(child.pid)) == lowered


def test_an_unlimited_or_missing_parent_does_not_clamp(
    owned_tasks: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    limits = ProcessLimits(extra_procs=5)

    def unlimited(_pid: int, _which: int) -> tuple[int, int]:
        return resource.RLIM_INFINITY, resource.RLIM_INFINITY

    monkeypatch.setattr(resource, "prlimit", unlimited)
    assert _nproc(limits.prlimit_argv(os.getpid())) == OWNED_TASKS + 5

    def gone(_pid: int, _which: int) -> tuple[int, int]:
        raise ProcessLookupError

    monkeypatch.setattr(resource, "prlimit", gone)
    assert _nproc(limits.prlimit_argv(os.getpid())) == OWNED_TASKS + 5


def test_the_program_limit_fits_inside_the_debuggers(
    tmp_path: Path, child: subprocess.Popen[bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tasks started by other sessions between the two counts must not push the program
    over GDB's hard limit: ``prlimit`` would be refused and the program never start."""
    monkeypatch.setattr("tracelab.sandbox.limits._uid_task_count", lambda: 100_000_000)
    resource.prlimit(child.pid, resource.RLIMIT_NPROC, (50, 50))
    session = GdbSession(tmp_path / "target", Settings())
    try:
        monkeypatch.setattr(type(session.transport), "pid", property(lambda _: child.pid))
        wrapper = next(c for c in session.setup_commands(tmp_path) if "exec-wrapper" in c)
    finally:
        session.close()
    assert "--nproc=50 " in wrapper
