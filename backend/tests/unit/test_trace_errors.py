"""Every failure of a trace run becomes one error event that names no sandbox path."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from pathlib import Path
from typing import NoReturn

import pytest

from tracelab.config import Settings
from tracelab.contracts.snapshot import ErrorEvent, TraceEvent
from tracelab.gdb.errors import TraceTimeout
from tracelab.sandbox.compiler import CompileResult
from tracelab.trace import engine as engine_module
from tracelab.trace.engine import TraceEngine

CODE = "int main(void) { return 0; }\n"


def _compiled(monkeypatch: pytest.MonkeyPatch, *, instrumented: bool = False) -> None:
    """Skip gcc: every run 'compiles' to a binary in its workspace."""

    def compile_c(_code: str, workdir: Path, *_: object, **__: object) -> CompileResult:
        return CompileResult(True, workdir / "target.c", workdir / "target", "", instrumented)

    monkeypatch.setattr(engine_module, "compile_c", compile_c)


def _raise(exc: BaseException) -> Callable[..., NoReturn]:
    def fail(*_: object, **__: object) -> NoReturn:
        raise exc

    return fail


def _run(tmp_path: Path, stdin: str | None = None) -> list[TraceEvent]:
    return list(TraceEngine(Settings(workspace_root=tmp_path)).run(CODE, stdin))


def _internal(tmp_path: Path, events: list[TraceEvent], name: str) -> None:
    assert events == [
        ErrorEvent(error_type="InternalTracerError", detail=f"Internal tracer error ({name}).")
    ]
    assert str(tmp_path) not in events[0].model_dump_json()


def test_a_workspace_that_cannot_be_created_is_an_error_event(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    full = OSError(28, "No space left on device", str(tmp_path / "trace-x"))
    monkeypatch.setattr(engine_module, "session_workspace", _raise(full))
    with caplog.at_level(logging.ERROR, logger=engine_module.__name__):
        events = _run(tmp_path)
    _internal(tmp_path, events, "OSError")
    # The whole exception, path included, stays in the server log.
    assert any(record.exc_info and record.exc_info[1] is full for record in caplog.records)


def test_a_failed_stdin_write_is_an_error_event(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _compiled(monkeypatch)
    monkeypatch.setattr(Path, "write_text", _raise(OSError(f"cannot write {tmp_path}/stdin.txt")))
    _internal(tmp_path, _run(tmp_path, stdin="42\n"), "OSError")


def test_a_journal_that_cannot_be_created_is_an_error_event(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _compiled(monkeypatch, instrumented=True)
    monkeypatch.setattr(
        engine_module, "create_journal", _raise(OSError(f"{tmp_path}/alloc.journal: EDQUOT"))
    )
    _internal(tmp_path, _run(tmp_path), "OSError")


def test_an_unexpected_failure_inside_the_session_names_no_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _compiled(monkeypatch)
    monkeypatch.setattr(
        engine_module, "build_inspectors", _raise(KeyError(f"{tmp_path}/target: no DWARF"))
    )
    before = set(os.listdir("/proc/self/fd"))
    events = _run(tmp_path)
    _internal(tmp_path, events, "KeyError")
    assert set(os.listdir("/proc/self/fd")) == before
    assert os.listdir(tmp_path) == []  # the workspace was removed


def test_a_trace_abort_keeps_its_own_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _compiled(monkeypatch)
    monkeypatch.setattr(engine_module, "build_inspectors", _raise(TraceTimeout("too slow")))
    assert _run(tmp_path) == [ErrorEvent(error_type="TimeoutError", detail="too slow")]


def test_a_cancelled_compile_ends_the_trace_quietly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[object] = []

    def compile_c(_code: str, workdir: Path, *_: object, **kwargs: object) -> CompileResult:
        seen.append(kwargs.get("cancel_event"))
        return CompileResult(
            False, workdir / "target.c", workdir / "target", "", False, cancelled=True
        )

    monkeypatch.setattr(engine_module, "compile_c", compile_c)
    engine = TraceEngine(Settings(workspace_root=tmp_path))
    assert list(engine.run(CODE)) == []
    assert seen == [engine.cancel_event]
