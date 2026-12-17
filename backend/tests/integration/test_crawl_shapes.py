"""Pointer shapes the crawl and the array passes must read right under real gcc/gdb."""

from __future__ import annotations

import pytest

from tracelab.config import Settings
from tracelab.contracts.snapshot import ExecutionSnapshot

from .heap_trace import HeapTrace, heap_trace

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("no_leftovers")]


def _settings(tmp_path_factory: pytest.TempPathFactory, name: str) -> Settings:
    return Settings(
        workspace_root=tmp_path_factory.mktemp(name) / "workspace",
        session_timeout_sec=30.0,
        step_inactivity_timeout_sec=3.0,
    )


def stop_at(run: HeapTrace, text: str) -> ExecutionSnapshot:
    """The last stop on the only line containing ``text`` (before that line runs)."""
    line = run.line(text)
    stops = [s for s in run.snapshots if s.line == line]
    assert stops, f"no stop on line {line}"
    return stops[-1]


# --------------------------------------------------------------------------- empty_structs
@pytest.fixture(scope="module")
def empty(tmp_path_factory: pytest.TempPathFactory) -> HeapTrace:
    return heap_trace("empty_structs.c", _settings(tmp_path_factory, "empty"))


def test_pointers_to_empty_gnu_structs_never_end_the_trace(empty: HeapTrace) -> None:
    assert empty.stdout == "x=7\n"
    assert empty.leaks == []


def test_the_holder_of_empty_structs_is_drawn(empty: HeapTrace) -> None:
    graph = stop_at(empty, 'printf("x=').graph
    assert graph is not None
    holders = [node for node in graph.nodes if node.type == "struct Holder"]
    assert len(holders) == 1
    assert holders[0].fields["x"] == 7
