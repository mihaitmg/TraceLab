"""A debugger session that fails while it is being built leaks no descriptor."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from tracelab.analysis.c_source import CSourceIndex
from tracelab.config import Settings
from tracelab.gdb import session as session_module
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
