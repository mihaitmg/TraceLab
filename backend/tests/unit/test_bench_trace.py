"""The trace benchmark's MI command counter."""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

from tracelab.config import Settings
from tracelab.contracts.snapshot import CompileErrorEvent, TraceEvent

SCRIPT = Path(__file__).parents[2] / "scripts" / "bench_trace.py"


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("bench_trace", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


bench = _load_script()


def test_count_mi_groups_commands_by_verb() -> None:
    counts = bench.count_mi(
        ["-exec-next", "-data-evaluate-expression x", "-data-evaluate-expression y"]
    )
    assert counts == {"-exec-next": 1, "-data-evaluate-expression": 2}


def test_count_mi_ignores_blank_commands() -> None:
    assert bench.count_mi(["", "  -exec-step  "]) == {"-exec-step": 1}


def test_median_of_odd_and_even_samples() -> None:
    assert bench.median([3.0, 1.0, 2.0]) == 2.0
    assert bench.median([4.0, 1.0, 2.0, 3.0]) == 2.5


class _CompileFailingEngine:
    def __init__(self, _settings: Settings) -> None:
        pass

    def run(self, _code: str, mode: str) -> Iterator[TraceEvent]:
        yield CompileErrorEvent(stderr="main.c:1:1: error: expected ';'")


def test_a_compile_error_fails_the_benchmark(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(bench, "TraceEngine", _CompileFailingEngine)

    with pytest.raises(SystemExit, match="expected ';'") as failure:
        bench.trace_once("int main(void) { return 0 }", Settings(workspace_root=tmp_path), "into")

    assert failure.value.code != 0
