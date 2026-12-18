"""A debugger session that fails while it is being built leaks no descriptor."""

from __future__ import annotations

import logging
import os
from pathlib import Path

import pytest

from tracelab.analysis.c_source import CSourceIndex
from tracelab.config import Settings
from tracelab.gdb import session as session_module
from tracelab.gdb.errors import GdbProcessError
from tracelab.gdb.mi_transport import MiResult
from tracelab.gdb.session import GdbSession
from tracelab.trace import engine as engine_module
from tracelab.trace.engine import TraceEngine


def _open_fds() -> set[str]:
    return set(os.listdir("/proc/self/fd"))


class _Boom(RuntimeError):
    pass


def _boom(*_: object, **__: object) -> None:
    raise _Boom("constructor failed")


def test_a_failed_transport_closes_the_inferior_pty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(session_module, "MiTransport", _boom)
    before = _open_fds()
    with pytest.raises(_Boom):
        GdbSession(tmp_path / "target", Settings(workspace_root=tmp_path))
    assert _open_fds() == before


def test_a_failed_extension_client_closes_the_pty_and_the_selector(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(session_module, "GdbExtension", _boom)
    before = _open_fds()
    with pytest.raises(_Boom):
        GdbSession(tmp_path / "target", Settings(workspace_root=tmp_path))
    assert _open_fds() == before


def test_a_trace_failing_before_gdb_starts_closes_its_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(engine_module, "build_inspectors", _boom)
    engine = TraceEngine(Settings(workspace_root=tmp_path))
    code = "int main(void) { return 0; }\n"
    before = _open_fds()
    with pytest.raises(_Boom):
        list(engine._trace(CSourceIndex(code), tmp_path / "target", None, "into", None, None))
    assert _open_fds() == before


# --------------------------------------------------------------------------- setup batch
class _SetupProbe:
    """Answers the setup batch, failing the commands that start with ``failing`` with
    ``message``."""

    def __init__(self, failing: str, message: str) -> None:
        self.failing = failing
        self.message = message
        self.executed: list[str] = []

    def commands(self, commands: list[str]) -> list[MiResult]:
        return [
            MiResult(0, "error", {"msg": self.message})
            if command.startswith(self.failing)
            else MiResult(0, "done")
            for command in commands
        ]

    def execute(self, command: str) -> None:
        self.executed.append(command)


@pytest.mark.parametrize(
    ("failing", "reported"),
    [
        ("-gdb-set exec-wrapper", "-gdb-set exec-wrapper failed"),
        ("-exec-arguments", "-exec-arguments failed"),
        ("-gdb-set disable-randomization", "-gdb-set disable-randomization failed"),
        ("-gdb-set environment", "-gdb-set environment failed"),
        ("-inferior-tty-set", "-inferior-tty-set failed"),
        ("-interpreter-exec console", "GDB Python extension unavailable"),
    ],
)
def test_a_rejected_launch_setting_fails_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failing: str,
    reported: str,
) -> None:
    """Without its wrapper the program would run without ``prlimit`` caps; without its
    arguments it would read the pty instead of its stdin file. The error names the setting
    only: the command's value and GDB's own reply may name a workspace path or the pty,
    so GDB's reply goes to the server log."""
    monkeypatch.setattr(session_module, "prlimit_available", lambda: True)
    journal = {"TRACELAB_ALLOC_JOURNAL": str(tmp_path / "alloc.journal")}
    session = GdbSession(
        tmp_path / "target", Settings(workspace_root=tmp_path), environment=journal
    )
    reply = f"{tmp_path}/alloc.journal: No such file or directory (/dev/pts/9)"
    probe = _SetupProbe(failing, reply)
    try:
        monkeypatch.setattr(session.transport, "start", lambda: None)
        monkeypatch.setattr(session.transport, "add_reader", lambda *_: None)
        monkeypatch.setattr(session, "commands", probe.commands)
        monkeypatch.setattr(session, "execute", probe.execute)
        monkeypatch.setattr(session, "stdin_path", tmp_path / "stdin.txt")
        with (
            caplog.at_level(logging.ERROR, logger=session_module.__name__),
            pytest.raises(GdbProcessError) as raised,
        ):
            session.start()
    finally:
        session.close()
    assert str(raised.value) == reported
    assert probe.executed == []
    assert [record.getMessage() for record in caplog.records] == [f"{reported}: {reply}"]
