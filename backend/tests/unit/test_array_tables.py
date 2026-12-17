"""``S **`` tables and ``T **`` matrices sized by the heap ledger (no gcc/gdb).

Allocations spelled with literals or a ``#define`` leave no frame scalar to infer a
length from: only the allocator journal's byte size can say how many slots there are.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.context import StopContext
from tracelab.analysis.scope_filter import ScopeFilter
from tracelab.config import Settings
from tracelab.contracts.snapshot import AllocationSite, CompoundElement
from tracelab.dwarf.type_resolver import TypeResolver
from tracelab.inspect.arrays import ArrayInspector, pointer_slice_expr, typed_slice_expr
from tracelab.inspect.classifier import ClassifiedFrame, PointerVar
from tracelab.inspect.context import Inspectors, StepFrame
from tracelab.inspect.snapshot_builder import build_inspectors

from .crawl_fakes import EvaluatorCrawler
from .test_crawl_words import FakeEvaluator

SOURCE = """\
#define SIZE 4
struct Item { int id; int qty; };
struct Link { int key; struct Link *next; };
int main(void) {
    struct Item **items = malloc(2 * sizeof(struct Item *));
    struct Link **table = calloc(SIZE, sizeof(struct Link *));
    int **grid = malloc(3 * sizeof(int *));
    for (int r = 0; r < 3; r++)
        grid[r] = malloc(4 * sizeof(int));
    return 0;
}
"""
LINE = 10

PTYPES = {
    "struct Item": "type = struct Item {\n    int id;\n    int qty;\n}",
    "struct Link": "type = struct Link {\n    int key;\n    struct Link *next;\n}",
}
SIZES = {"sizeof(struct Item *)": "8", "sizeof(struct Link *)": "8", "sizeof(int *)": "8"}
SIZES |= {"sizeof(int)": "4"}

ITEMS, TABLE, GRID = "0x405010", "0x405040", "0x405080"
I0, I1, L0 = "0x4050c0", "0x4050e0", "0x405100"
ROWS = ("0x405200", "0x405220", "0x405240")
WORKSPACE = Path("/nonexistent")


def _inspectors(answers: Mapping[str, str]) -> Inspectors:
    source = CSourceIndex(SOURCE)
    evaluator = FakeEvaluator(SIZES | dict(answers))
    types = TypeResolver(lambda name: PTYPES.get(name.strip(), ""))
    ins = build_inspectors(
        Settings(workspace_root=WORKSPACE),
        source,
        ScopeFilter(source),
        evaluator,
        types,
        extension=EvaluatorCrawler(evaluator, types),
    )
    return ins


def _allocate(ins: Inspectors, address: str, size: int) -> None:
    site = AllocationSite(line=5, function="main", size=size, step=1)
    ins.heap.record_allocation(address, size, site)


def _step() -> StepFrame:
    return StepFrame(ctx=StopContext("main", LINE, ("main",)), step=2)


def _var(name: str, target: str, address: str) -> PointerVar:
    return PointerVar(name=name, target=target, address=address, frame_level=0, owner_func="main")


def test_a_literal_sized_table_of_value_structs_is_drawn() -> None:
    ins = _inspectors(
        {
            pointer_slice_expr(ITEMS, 2): f"{{{I0}, {I1}}}",
            f"*((struct Item *){I0})": "{id = 1, qty = 5}",
            f"*((struct Item *){I1})": "{id = 2, qty = 9}",
        }
    )
    _allocate(ins, ITEMS, 16)
    frame = ClassifiedFrame(struct_tables=[_var("items", "struct Item", ITEMS)])
    [snap] = ArrayInspector(ins).inspect(frame, _step())
    assert snap.name == "items"
    assert snap.capacity == 2
    fields = [e.fields for e in snap.elements if isinstance(e, CompoundElement)]
    assert fields == [{"id": 1, "qty": 5}, {"id": 2, "qty": 9}]


def test_a_macro_sized_bucket_table_registers_every_slot() -> None:
    """``calloc(SIZE, sizeof(struct Link *))``: ``SIZE`` is no frame scalar."""
    ins = _inspectors({pointer_slice_expr(TABLE, 4): f"{{0x0, {L0}, 0x0, 0x0}}"})
    _allocate(ins, TABLE, 32)
    frame = ClassifiedFrame(struct_tables=[_var("table", "struct Link", TABLE)])
    assert ArrayInspector(ins).inspect(frame, _step()) == []
    assert frame.struct_roots == {"table[1]": (L0, "struct Link")}


def test_a_released_table_is_never_inferred_back() -> None:
    ins = _inspectors({pointer_slice_expr(TABLE, 4): f"{{0x0, {L0}, 0x0, 0x0}}"})
    _allocate(ins, TABLE, 32)
    ins.heap.mark_freed(TABLE, 2, freed_by="table")
    frame = ClassifiedFrame(
        struct_tables=[_var("table", "struct Link", TABLE)], scalars={"SIZE": 4}
    )
    ArrayInspector(ins).inspect(frame, _step())
    assert frame.struct_roots == {}


def test_a_literal_sized_row_matrix_takes_rows_and_columns_from_the_ledger() -> None:
    answers = {pointer_slice_expr(GRID, 3): "{" + ", ".join(ROWS) + "}"}
    answers |= {
        typed_slice_expr("int", row, 4): "{" + ", ".join(str(r * 10 + c) for c in range(4)) + "}"
        for r, row in enumerate(ROWS)
    }
    ins = _inspectors(answers)
    _allocate(ins, GRID, 24)
    for row in ROWS:
        _allocate(ins, row, 16)
    frame = ClassifiedFrame(pointer_matrices=[_var("grid", "int", GRID)])
    [snap] = ArrayInspector(ins).inspect(frame, _step())
    assert snap.kind == "matrix"
    assert snap.dimensions == [3, 4]
    assert snap.rows == [[0, 1, 2, 3], [10, 11, 12, 13], [20, 21, 22, 23]]


def test_ledger_columns_win_over_a_frame_scalar_guess() -> None:
    """With an unrelated ``k = 2`` in the frame, the old fallback drew two columns."""
    answers = {pointer_slice_expr(GRID, 3): "{" + ", ".join(ROWS) + "}"}
    answers |= {typed_slice_expr("int", row, 4): "{1, 2, 3, 4}" for row in ROWS}
    ins = _inspectors(answers)
    _allocate(ins, GRID, 24)
    for row in ROWS:
        _allocate(ins, row, 16)
    frame = ClassifiedFrame(pointer_matrices=[_var("grid", "int", GRID)], scalars={"k": 2})
    [snap] = ArrayInspector(ins).inspect(frame, _step())
    assert snap.dimensions == [3, 4]
