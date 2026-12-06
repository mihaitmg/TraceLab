"""The showcase preset: it traces cleanly, feeds every visualizer and passes Memcheck.

The fixture is a byte-identical copy of ``frontend/src/presets/c/showcase_demo.c``
(a Vitest test pins the copy), so the static demo's recording replays a program this
suite proves correct on the real toolchain.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

import pytest

from tracelab.config import Settings
from tracelab.contracts.snapshot import CompletedEvent, ExecutionSnapshot, TraceEvent
from tracelab.trace.engine import TraceEngine
from tracelab.valgrind.runner import run_memcheck

from .conftest import fixture_source

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("no_leftovers")]

SHOWCASE = "showcase_demo.c"
EXPECTED_ROUTE = "route: 0 -> 2 -> 3 -> 4 (3 edges, cost 12)"
TAINTED_KINDS = {"uaf_read", "oob_read"}
"""Hazards on values read through freed or out-of-bounds memory; ``dangling`` locals
(a pointer still holding a block just passed to ``free()``) are expected."""


@dataclass(frozen=True)
class ShowcaseTrace:
    events: list[TraceEvent]

    @property
    def snapshots(self) -> list[ExecutionSnapshot]:
        return [e for e in self.events if isinstance(e, ExecutionSnapshot)]

    @property
    def completed(self) -> CompletedEvent:
        last = self.events[-1]
        assert isinstance(last, CompletedEvent), last
        return last

    @property
    def stdout(self) -> str:
        parts = [s.stdout_delta or "" for s in self.snapshots]
        return "".join(parts) + (self.completed.stdout_delta or "")


@pytest.fixture(scope="module")
def showcase(tmp_path_factory: pytest.TempPathFactory) -> ShowcaseTrace:
    settings = Settings(workspace_root=tmp_path_factory.mktemp("showcase") / "workspace")
    return ShowcaseTrace(list(TraceEngine(settings).run(fixture_source(SHOWCASE))))


def test_showcase_traces_cleanly(showcase: ShowcaseTrace) -> None:
    completed = showcase.completed
    assert completed.exit_code == 0
    assert completed.signal is None
    snapshots = showcase.snapshots
    assert 300 <= len(snapshots) <= 800
    assert all(not s.memory_warnings for s in snapshots)
    tainted = [
        (s.step, name, hazard.kind)
        for s in snapshots
        for frame_hazards in (
            s.stack_frames.hazards,
            *(caller.hazards for caller in s.stack_frames.callers),
        )
        for name, hazard in frame_hazards.items()
        if hazard.kind in TAINTED_KINDS
    ]
    assert tainted == []
    assert EXPECTED_ROUTE in showcase.stdout


def test_showcase_exercises_every_visualizer(showcase: ShowcaseTrace) -> None:
    snapshots = showcase.snapshots
    arrays = [a for s in snapshots for a in s.arrays]
    assert any(a.dimensions is not None and len(a.dimensions) == 2 for a in arrays)
    assert any(a.frame_depth >= 1 for a in arrays)
    assert max(len(s.call_stack) for s in snapshots) >= 4
    assert max(len(s.graph.nodes) for s in snapshots) >= 8
    logical_sizes = [
        len(payload.nodes)
        for s in snapshots
        for payload in (s.logical_graph, s.graph.logical_graph)
        if payload is not None
    ]
    assert max(logical_sizes, default=0) >= 5
    assert any(node.is_freed for s in snapshots for node in s.graph.nodes)


@pytest.mark.skipif(shutil.which("valgrind") is None, reason="valgrind is required")
def test_showcase_passes_memcheck(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path / "workspace")
    result = run_memcheck(fixture_source(SHOWCASE), None, settings)
    assert result.status == "completed"
    assert result.is_clean
    assert result.errors == []
    heap = result.heap_summary
    assert heap.total_allocs == heap.total_frees
    assert heap.in_use_at_exit_bytes == 0
