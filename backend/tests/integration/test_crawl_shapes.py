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


# --------------------------------------------------------------------------- literal_sized_tables
@pytest.fixture(scope="module")
def tables(tmp_path_factory: pytest.TempPathFactory) -> HeapTrace:
    return heap_trace("literal_sized_tables.c", _settings(tmp_path_factory, "tables"))


def test_a_literal_sized_row_matrix_is_drawn_whole(tables: HeapTrace) -> None:
    arrays = {a.name: a for a in stop_at(tables, 'printf("grid=').arrays}
    assert "grid" in arrays, sorted(arrays)
    grid = arrays["grid"]
    assert grid.kind == "matrix"
    assert grid.dimensions == [3, 4]
    assert grid.rows == [[0, 1, 2, 3], [10, 11, 12, 13], [20, 21, 22, 23]]


def test_a_literal_sized_table_of_value_structs_is_drawn(tables: HeapTrace) -> None:
    arrays = {a.name: a for a in stop_at(tables, 'printf("grid=').arrays}
    assert "items" in arrays, sorted(arrays)
    assert arrays["items"].capacity == 2
    fields = [getattr(e, "fields", None) for e in arrays["items"].elements]
    assert fields == [{"id": 1, "qty": 5}, {"id": 2, "qty": 10}]


def test_every_chain_of_a_macro_sized_bucket_table_is_drawn(tables: HeapTrace) -> None:
    graph = stop_at(tables, 'printf("grid=').graph
    assert graph is not None
    keys = sorted(n.fields["key"] for n in graph.nodes if n.type == "struct Node")
    assert keys == [1, 2, 3, 4, 5, 6]


def test_literal_sized_tables_stay_clean(tables: HeapTrace) -> None:
    assert tables.stdout == "grid=23 items=10\n"
    assert tables.leaks == []


# --------------------------------------------------------------------------- crawl_field_routing
@pytest.fixture(scope="module")
def routing(tmp_path_factory: pytest.TempPathFactory) -> HeapTrace:
    return heap_trace("crawl_field_routing.c", _settings(tmp_path_factory, "routing"))


def test_a_buffer_held_through_a_void_member_keeps_its_ledger_length(routing: HeapTrace) -> None:
    arrays = {a.name: a for a in stop_at(routing, 'printf("view=').arrays}
    assert "view" in arrays, sorted(arrays)
    assert arrays["view"].capacity == 4
    assert arrays["view"].elements == [0, 1, 4, 9]


def test_unions_are_crawled_and_a_triple_pointer_is_never_read_as_a_node(
    routing: HeapTrace,
) -> None:
    """Reading ``far``'s slots as ``struct Node *`` drew ``table`` as a second node."""
    graph = stop_at(routing, 'printf("view=').graph
    assert graph is not None
    types = sorted(node.type for node in graph.nodes)
    assert types == ["struct Holder", "struct Node", "union Cell"]
    node = next(n for n in graph.nodes if n.type == "struct Node")
    assert node.fields["key"] == 42


def test_routed_fields_stay_clean(routing: HeapTrace) -> None:
    assert routing.stdout == "view=9 key=42\n"
    assert routing.leaks == []
