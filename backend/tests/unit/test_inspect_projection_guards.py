"""Pure guards used by the array and logical-graph passes."""

from __future__ import annotations

from typing import Any

from tracelab.analysis.context import StopContext
from tracelab.contracts.snapshot import GraphNode, MatrixAccess, Scalar
from tracelab.inspect.array_reads import frame_view
from tracelab.inspect.classifier import CallerLocals, ClassifiedFrame, path_root
from tracelab.inspect.context import StepFrame
from tracelab.inspect.logical_graph import points_to_itself, self_pointer_fields
from tracelab.inspect.matrix_reads import align_matrix_rows, guard_matrix_access


# --------------------------------------------------------------------------- T ** rows
def test_freed_rows_keep_their_index() -> None:
    readable: dict[int, list[Scalar]] = {1: [10, 11], 2: [20, 21]}
    assert align_matrix_rows(3, readable) == [[], [10, 11], [20, 21]]


def test_rows_not_yet_allocated_are_empty_slots() -> None:
    assert align_matrix_rows(3, {0: [0, 0]}) == [[0, 0], [], []]


def test_aligned_rows_are_copies() -> None:
    row: list[Scalar] = [1, 2]
    aligned = align_matrix_rows(1, {0: row})
    aligned[0].append(3)
    assert row == [1, 2]


def _access(row: int | None) -> MatrixAccess:
    return MatrixAccess(row_var="r", row_val=row, col_var="c", col_val=1, target_repr="m[r][c]")


def test_access_into_a_freed_row_is_dropped() -> None:
    assert guard_matrix_access(_access(0), {0}) is None


def test_access_into_a_live_row_is_kept() -> None:
    access = _access(2)
    assert guard_matrix_access(access, {0, 1}) is access


def test_access_without_a_row_value_is_kept() -> None:
    access = _access(None)
    assert guard_matrix_access(access, {0}) is access
    assert guard_matrix_access(None, {0}) is None


# --------------------------------------------------------------------------- vertex tables
def _node(address: str, fields: dict[str, Any]) -> GraphNode:
    return GraphNode(id=address, type="S", label=address, fields=fields, is_active=False)


def test_self_rooted_vertex_points_to_itself() -> None:
    assert points_to_itself(_node("0x405040", {"a": 0, "b": 0, "up": "0x405040"}))


def test_zero_padded_address_is_the_same_block() -> None:
    assert points_to_itself(_node("0x405040", {"up": "0x0000405040"}))


def test_fresh_uninitialised_block_does_not_point_to_itself() -> None:
    assert not points_to_itself(_node("0x405060", {"a": 0, "b": 0, "up": "NULL"}))


def test_chain_node_pointing_elsewhere_is_not_self_rooted() -> None:
    assert not points_to_itself(_node("0x4052a0", {"to": 1, "w": 4, "nx": "0x4052c0"}))


def test_scalar_equal_to_the_address_is_ignored() -> None:
    assert not points_to_itself(_node("0x405040", {"a": 4214848}))
    assert not points_to_itself(None)


def test_self_pointer_fields_name_every_field_holding_the_own_address() -> None:
    node = _node("0x405040", {"a": 1, "up": "0x405040", "next": "0x405060", "self": "0x405040"})
    assert self_pointer_fields(node) == ["up", "self"]
    assert self_pointer_fields(_node("0x405040", {"up": "NULL"})) == []


# --------------------------------------------------------------------------- frame ownership
def test_access_path_root_is_the_variable_it_starts_from() -> None:
    assert path_root("g->adj") == "g"
    assert path_root("nodes[3]->vals") == "nodes"
    assert path_root("fact#1:node->data") == "node"
    assert path_root("buf") == "buf"


def test_caller_arrays_resolve_in_their_own_frame() -> None:
    frame = ClassifiedFrame(
        leaf_scalars={"a": 4, "b": 2},
        callers=[CallerLocals(0, 1, "main", 30, {"i": 1, "j": 1}, {"i": 1, "j": 1})],
    )
    step = StepFrame(ctx=StopContext("min", 6, ("main", "min")), step=9)
    sent: list[str] = []

    def evaluate(expr: str) -> int | None:
        sent.append(expr)
        return 0

    leaf = frame_view(frame, step, 0, evaluate)
    assert (leaf.ctx, leaf.scalars, leaf.depth) == (step.ctx, {"a": 4, "b": 2}, 1)

    caller = frame_view(frame, step, 1, evaluate)
    assert caller.ctx == StopContext("main", 30, ("main",))
    assert caller.scalars == {"i": 1, "j": 1}
    assert caller.depth == 0
    assert caller.evaluate("i - 1") == 0
    assert caller.evaluate("a + 1") is None  # a leaf name never resolves for main
    assert sent == ["(1) - 1"]
