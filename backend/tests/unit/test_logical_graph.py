"""Logical projection of vertex tables and index forests, without a debugger."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

import pytest

from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.context import StopContext
from tracelab.analysis.scope_filter import ScopeFilter
from tracelab.config import Settings
from tracelab.contracts.snapshot import (
    ArraySnapshot,
    GraphEdge,
    GraphNode,
    GraphSnapshot,
    LogicalGraphPayload,
)
from tracelab.dwarf.type_resolver import TypeResolver
from tracelab.inspect.classifier import ClassifiedFrame
from tracelab.inspect.context import Inspectors, StepFrame
from tracelab.inspect.logical_graph import LogicalGraphBuilder, identity_field
from tracelab.inspect.snapshot_builder import build_inspectors

SOURCE = """\
int up[4];
int root(int v) { while (v != up[v]) v = up[v]; return v; }
int main(void) { return root(0); }
"""

A, B, C = "0x405010", "0x405030", "0x405050"


class NoEvaluator:
    def evaluate(self, expr: str) -> str | None:
        return None

    def evaluate_many(self, exprs: Iterable[str]) -> dict[str, str | None]:
        return dict.fromkeys(exprs)

    def evaluate_int(self, expr: str) -> int | None:
        return None

    def read_memory_many(
        self, ranges: Sequence[tuple[int, int]]
    ) -> dict[tuple[int, int], bytes | None]:
        return dict.fromkeys(ranges)


@pytest.fixture
def ins() -> Inspectors:
    source = CSourceIndex(SOURCE)
    return build_inspectors(
        Settings(workspace_root=Path("/nonexistent")),
        source,
        ScopeFilter(source),
        NoEvaluator(),
        TypeResolver(lambda _: ""),
    )


def _block(addr: str, **fields: Any) -> GraphNode:
    return GraphNode(id=addr, type="struct S", label=addr, fields=fields, is_active=False)


def _project(
    ins: Inspectors,
    heads: list[str | None],
    blocks: list[GraphNode],
    edges: list[GraphEdge] | None = None,
    arrays: list[ArraySnapshot] | None = None,
) -> LogicalGraphPayload:
    if heads:
        ins.containers.register("0x4052a0", len(heads), heads, "struct S")
    step = StepFrame(ctx=StopContext("main", 3, ("main",)), step=1)
    physical = GraphSnapshot(nodes=blocks, edges=edges or [])
    projection = LogicalGraphBuilder(ins).build(physical, arrays or [], ClassifiedFrame(), step)
    assert projection is not None
    return projection.payload


def _edges(payload: LogicalGraphPayload) -> set[tuple[str, str, str]]:
    return {(e.source, e.target, e.label) for e in payload.edges}


# --------------------------------------------------------------------------- vertex tables
def test_self_rooted_vertices_keep_their_parent_loop_and_fields(ins: Inspectors) -> None:
    blocks = [
        _block(A, key=0, size=0, up=A),
        _block(B, key=1, size=0, up=B),
        _block(C, key=2, size=1, up=C),
    ]
    payload = _project(ins, [A, B, C], blocks)
    assert _edges(payload) == {
        ("vertex-0", "vertex-0", "up"),
        ("vertex-1", "vertex-1", "up"),
        ("vertex-2", "vertex-2", "up"),
    }
    assert all(e.field_order_idx == 2 for e in payload.edges)
    assert payload.is_forest
    # ``size: 0`` on vertex 0 equals the index but is not the identity field.
    assert [n.label for n in payload.nodes] == [
        "Node 0 (size: 0)",
        "Node 1 (size: 0)",
        "Node 2 (size: 1)",
    ]
    assert payload.nodes[0].fields == {"vertex": 0, "key": 0, "size": 0}


def test_joined_vertices_keep_root_loops_only(ins: Inspectors) -> None:
    blocks = [_block(A, key=0, size=1, up=A), _block(B, key=1, size=0, up=A)]
    joined = [GraphEdge(source=B, target=A, label="up", field_order_idx=2)]
    payload = _project(ins, [A, B], blocks, joined)
    assert _edges(payload) == {("vertex-0", "vertex-0", "up"), ("vertex-1", "vertex-0", "up")}
    assert payload.is_forest


def test_a_fresh_block_alone_already_shows_its_fields(ins: Inspectors) -> None:
    # ``nodes[0] = malloc(...)`` before any field is set: no topology proves the
    # table yet, but the block's (zeroed) fields are on its vertex.
    payload = _project(ins, [A, None, None], [_block(A, key=0, size=0, up="NULL")])
    assert payload.edges == []
    assert payload.nodes[0].fields == {"vertex": 0, "key": 0, "size": 0}
    assert payload.nodes[0].label == "Node 0 (size: 0)"
    assert payload.nodes[1].fields == {"vertex": 1}


def test_a_table_of_freed_blocks_is_not_read_as_a_forest(ins: Inspectors) -> None:
    # After ``free(nodes[i])`` the slots still hold addresses, but no block is live:
    # nothing proves a vertex table, so no forest (and no physical stand-in) appears.
    payload = _project(ins, [A, B], [])
    assert payload.edges == []
    assert not payload.is_forest
    assert [n.fields for n in payload.nodes] == [{"vertex": 0}, {"vertex": 1}]


def test_adjacency_chains_are_still_projected_as_edges(ins: Inspectors) -> None:
    blocks = [_block(A, to=1, w=4, nx="NULL"), _block(B, to=0, w=2, nx="NULL")]
    payload = _project(ins, [A, B], blocks)
    assert _edges(payload) == {("vertex-0", "vertex-1", "w: 4"), ("vertex-1", "vertex-0", "w: 2")}
    assert payload.nodes[0].fields == {"vertex": 0}
    assert not payload.is_forest


def test_identity_field_tolerates_one_fresh_block() -> None:
    initialised = (0, _block(A, key=0, size=0))
    fresh = (1, _block(B, key=0, size=0))
    assert identity_field([initialised]) == "key"
    assert identity_field([initialised, fresh]) == "key"
    third = (2, _block(C, key=2, size=0))
    assert identity_field([initialised, fresh, third]) == "key"
    assert identity_field([(1, _block(B, size=4)), (2, _block(C, size=7))]) is None
    assert identity_field([]) is None


def test_logical_graph_ignores_leaked_nodes(ins: Inspectors) -> None:
    # A leaked card replayed from the ledger keeps its old address: even when a table
    # slot still names it, it is not a vertex block and its edges are not topology.
    leaked = _block(C, key=2, size=0, up=A).model_copy(update={"status": "leaked"})
    blocks = [_block(A, key=0, size=0, up=A), _block(B, key=1, size=0, up=B), leaked]
    stale = [GraphEdge(source=C, target=A, label="up", field_order_idx=2)]
    payload = _project(ins, [A, B, C], blocks, stale)
    assert _edges(payload) == {("vertex-0", "vertex-0", "up"), ("vertex-1", "vertex-1", "up")}
    assert payload.nodes[2].fields == {"vertex": 2}
    assert all(n.id != C for n in payload.nodes)


# --------------------------------------------------------------------------- index forest
def test_index_forest_roots_point_to_themselves(ins: Inspectors) -> None:
    up = ArraySnapshot(name="up", type="int", elements=[0, 0, 2, 2])
    projection = LogicalGraphBuilder(ins).build(
        GraphSnapshot(),
        [up],
        ClassifiedFrame(),
        StepFrame(ctx=StopContext("main", 3, ("main",)), step=1),
    )
    assert projection is not None
    assert _edges(projection.payload) == {
        ("vertex-0", "vertex-0", "up"),
        ("vertex-1", "vertex-0", "up"),
        ("vertex-2", "vertex-2", "up"),
        ("vertex-3", "vertex-2", "up"),
    }
    # The physical index cards mark roots with ``role: root``, not with a loop.
    assert projection.physical_fallback is not None
    assert all(e.source != e.target for e in projection.physical_fallback.edges)
