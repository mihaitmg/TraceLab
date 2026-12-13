"""Memcheck outcome mapping from Valgrind's output files (no valgrind needed)."""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path

import pytest

from tracelab.config import Settings
from tracelab.contracts.audit import AuditResponse
from tracelab.valgrind import runner
from tracelab.valgrind.process import VALGRIND_OUT_OF_MEMORY, ValgrindRun, valgrind_limits
from tracelab.valgrind.runner import CANCELLED, OUT_OF_MEMORY, REPORT_CUT_OFF

CLEAN_XML = '<?xml version="1.0"?>\n<valgrindoutput>\n<protocolversion>4</protocolversion>\n'
CLOSED_XML = CLEAN_XML + "</valgrindoutput>\n"
XTREE_HEADER = (
    "# callgrind format\nversion: 1\ncreator: xtree-1\npositions: line\n"
    "events: curB curBk totB totBk totFdB totFdBk\n"
)
CLEAN_XTREE = XTREE_HEADER + "totals: 0 0 4224 6 4224 16\n"

Files = dict[str, str]


def _execute(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, files: Files, run: ValgrindRun
) -> AuditResponse:
    def fake_run(argv: list[str], cwd: Path, *_: object, **__: object) -> ValgrindRun:
        for name, text in files.items():
            (cwd / name).write_text(text)
        return run

    monkeypatch.setattr(runner, "run_valgrind", fake_run)
    return runner._execute(tmp_path / "target", tmp_path, None, Settings())


EXITED = ValgrindRun(timed_out=False, exit_code=0, signal=None)
Execute = Callable[[Files, ValgrindRun], AuditResponse]


@pytest.fixture
def execute(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Execute:
    return lambda files, run: _execute(tmp_path, monkeypatch, files, run)


def test_whole_report_of_a_clean_program_is_clean(execute: Execute) -> None:
    result = execute({"memcheck.xml": CLOSED_XML, "xtmemory.kcg": CLEAN_XTREE}, EXITED)
    assert (result.status, result.detail, result.is_clean) == ("completed", None, True)
    assert result.heap_summary.total_frees == 16


def test_program_without_heap_allocations_is_clean(execute: Execute) -> None:
    no_allocation = XTREE_HEADER + "totals: (null)\n"
    result = execute({"memcheck.xml": CLOSED_XML, "xtmemory.kcg": no_allocation}, EXITED)
    assert (result.status, result.detail, result.is_clean) == ("completed", None, True)


def test_cut_null_totals_are_not_read_as_no_allocation(execute: Execute) -> None:
    cut = XTREE_HEADER + "totals: (nul"
    result = execute({"memcheck.xml": CLOSED_XML, "xtmemory.kcg": cut}, EXITED)
    assert (result.detail, result.is_clean) == (REPORT_CUT_OFF, False)


def test_out_of_memory_is_an_error_without_paths(tmp_path: Path, execute: Execute) -> None:
    log = f"==7== \n==7==     {VALGRIND_OUT_OF_MEMORY}: \n==7==   {tmp_path}/target\n"
    result = execute(
        {"memcheck.xml": CLEAN_XML, "memcheck.log": log},
        ValgrindRun(timed_out=False, exit_code=1, signal=None),
    )
    assert result.status == "error"
    assert result.detail == OUT_OF_MEMORY
    assert result.is_clean is False
    assert VALGRIND_OUT_OF_MEMORY in result.log
    assert str(tmp_path) not in result.log


def test_program_printing_the_out_of_memory_message_still_completes(execute: Execute) -> None:
    files = {
        "memcheck.xml": CLOSED_XML,
        "xtmemory.kcg": CLEAN_XTREE,
        "stderr.txt": f"{VALGRIND_OUT_OF_MEMORY}\n",
    }
    result = execute(files, EXITED)
    assert (result.status, result.detail, result.is_clean) == ("completed", None, True)


def test_unclosed_report_is_never_clean(execute: Execute) -> None:
    result = execute({"memcheck.xml": CLEAN_XML, "xtmemory.kcg": CLEAN_XTREE}, EXITED)
    assert result.status == "completed"
    assert result.detail == REPORT_CUT_OFF
    assert result.is_clean is False


def test_missing_heap_totals_are_never_clean(execute: Execute) -> None:
    result = execute({"memcheck.xml": CLOSED_XML}, EXITED)
    assert result.status == "completed"
    assert result.detail == REPORT_CUT_OFF
    assert result.is_clean is False


def test_heap_totals_cut_mid_number_are_not_read(execute: Execute) -> None:
    # SIGKILL or the file-size limit can stop the xtree file mid-line: "16" becomes "1".
    cut = CLEAN_XTREE.removesuffix("6\n")
    result = execute({"memcheck.xml": CLOSED_XML, "xtmemory.kcg": cut}, EXITED)
    assert result.heap_summary.total_frees != 1
    assert result.is_clean is False


def test_execute_passes_the_limits_and_the_cancel_event(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, object] = {}

    def fake_run(argv: list[str], cwd: Path, *_: object, **kwargs: object) -> ValgrindRun:
        seen.update(kwargs)
        return ValgrindRun(timed_out=False, exit_code=None, signal=None, cancelled=True)

    monkeypatch.setattr(runner, "run_valgrind", fake_run)
    settings, cancel = Settings(), threading.Event()
    result = runner._execute(tmp_path / "target", tmp_path, None, settings, cancel_event=cancel)
    assert seen["limits"] == valgrind_limits(settings)
    assert seen["cancel_event"] is cancel
    assert (result.status, result.detail, result.is_clean) == ("error", CANCELLED, False)


def test_cancelled_audit_never_compiles(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_compile(*_: object, **__: object) -> None:
        raise AssertionError("compiled after cancellation")

    monkeypatch.setattr(runner, "compile_c", no_compile)
    cancel = threading.Event()
    cancel.set()
    result = runner.run_memcheck(
        "int main(void) { return 0; }", None, Settings(workspace_root=tmp_path), cancel_event=cancel
    )
    assert (result.status, result.detail) == ("error", CANCELLED)
