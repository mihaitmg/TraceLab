"""Bounds of pointers to arrays and of allocations smaller than one element."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import pytest

from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.context import StopContext
from tracelab.analysis.scope_filter import ScopeFilter
from tracelab.config import Settings
from tracelab.contracts.snapshot import AllocationSite, MemoryWarning
from tracelab.dwarf.array_types import leading_dimension, points_at_array, subscript_type
from tracelab.dwarf.type_resolver import TypeResolver
from tracelab.gdb.frames import FrameSnapshot, FrameVar
from tracelab.inspect.classifier import FrameClassifier
from tracelab.inspect.context import StepFrame
from tracelab.inspect.memory_safety import MemorySafetyMonitor

from .crawl_fakes import inspectors_with_crawler
from .test_memory_safety import ScriptedEvaluator

BLOCK = "0x405030"
PTYPES = {
    "struct Msg": "type = struct Msg {\n    int tag;\n    char body[60];\n}",
    "Id": "type = int",
    "Row": "type = int [4]",
    "Rows": "type = int (*)[4]",
    "Callback": "type = int (*)(int)",
}


def _monitor(line: str, answers: Mapping[str, str] | None = None) -> MemorySafetyMonitor:
    source = CSourceIndex(f"int main(void) {{\n{line}\nreturn 0;\n}}\n")
    ins = inspectors_with_crawler(
        Settings(workspace_root=Path("/nonexistent")),
        source,
        ScopeFilter(source),
        ScriptedEvaluator(answers),
        TypeResolver(lambda name: PTYPES.get(name.strip(), "")),
    )
    return MemorySafetyMonitor(ins)


def _ctx(line: int) -> StopContext:
    return StopContext(func="main", line=line, call_stack=("main",))


def _frame(decl: str, value: str | None = BLOCK) -> FrameSnapshot:
    return FrameSnapshot(call_stack=("main",), variables=(FrameVar("m", decl, value, 0, "main"),))


def _allocated(monitor: MemorySafetyMonitor, size: int) -> None:
    site = AllocationSite(line=1, function="main", size=size, step=1)
    monitor.ins.heap.record_allocation(BLOCK, size, site)


def _run(monitor: MemorySafetyMonitor, frame: FrameSnapshot) -> list[MemoryWarning]:
    monitor.prepare(frame, _ctx(2))
    return monitor.observe(frame, _ctx(3)).warnings


# --------------------------------------------------------------------------- type spellings
@pytest.mark.parametrize(
    ("decl", "dimension", "element", "to_array"),
    [
        ("int (*)[4]", None, "int [4]", True),
        ("const int (*)[2][3]", None, "int [2][3]", True),
        ("int (* const)[4]", None, "int [4]", True),
        ("int (**)[4]", None, "int (*)[4]", False),
        ("struct Cell *(*)[4]", None, "struct Cell *[4]", True),
        ("int (*[3])[4]", None, None, False),
        ("int (*[2])(int)", None, None, False),
        ("int (*)(int)", None, None, False),
        ("int [3][4]", 3, "int [4]", False),
        ("int [4]", 4, "int", False),
        ("int *", None, "int", False),
        ("int[3][5]", 3, "int [5]", False),
        ("struct Cell *[8]", 8, "struct Cell *", False),
        ("const int **", None, "int *", False),
        ("struct Cell", None, None, False),
    ],
)
def test_array_shapes(
    decl: str, dimension: int | None, element: str | None, to_array: bool
) -> None:
    assert leading_dimension(decl) == dimension
    assert subscript_type(decl) == element
    assert points_at_array(decl) is to_array


# --------------------------------------------------------------------------- pointer to array
ROWS = {"sizeof(int [4])": "16"}


@pytest.mark.parametrize(
    ("line", "flagged"),
    [
        ("m[5][0] = 1;", None),
        ("m[0][5] = 1;", ("m[0][5]", 5, 4)),
        ("m[8][0] = 1;", ("m[8]", 8, 8)),
    ],
)
def test_rows_are_bounded_by_the_block_and_columns_by_the_type(
    line: str, flagged: tuple[str, int, int] | None
) -> None:
    monitor = _monitor(line, ROWS)
    _allocated(monitor, 8 * 16)
    found = [(w.expression, w.index, w.length) for w in _run(monitor, _frame("int (*)[4]"))]
    assert found == ([flagged] if flagged else [])


def test_a_stack_matrix_parameter_has_no_proven_row_count() -> None:
    """``void f(int m[][4])``: ``m[5]`` may be a valid row of the caller's matrix."""
    frame = _frame("int (*)[4]", "0x7fffffffd870")
    assert _run(_monitor("m[5][0] = 1;", ROWS), frame) == []


def test_a_freed_pointer_to_array_is_dangling_and_its_use_reported() -> None:
    monitor = _monitor("m[1][1] = 1;")
    _allocated(monitor, 64)
    monitor.ins.heap.mark_freed(BLOCK, 1, freed_by="m")
    frame = _frame("int (*)[4]")
    (warning,) = _run(monitor, frame)
    assert (warning.kind, warning.expression, warning.address) == (
        "use_after_free",
        "m[1]",
        BLOCK,
    )
    assert monitor.observe(frame, _ctx(3)).leaf["m"].kind == "dangling"
    # The hazard is only shown on a listed local.
    shown = FrameClassifier(monitor.ins).classify(frame, StepFrame(ctx=_ctx(3), step=3))
    assert shown.locals == {"m": BLOCK}


@pytest.mark.parametrize(
    ("decl", "dangling"),
    [
        ("Row *", True),
        ("Rows", True),
        ("void *", True),
        ("Id *", True),
        ("struct Msg *", True),
        ("struct Msg **", True),
        ("int", False),
        ("Row", False),
        ("int *[4]", False),
        ("int (*)(int)", False),
        ("Callback", False),
        ("struct Msg", False),
    ],
)
def test_every_spelling_of_a_data_pointer_can_dangle(decl: str, dangling: bool) -> None:
    monitor = _monitor("return 0;")
    _allocated(monitor, 64)
    monitor.ins.heap.mark_freed(BLOCK, 1, freed_by="m")
    hazards = monitor.observe(_frame(decl), _ctx(3)).leaf
    assert {name: hazard.kind for name, hazard in hazards.items()} == (
        {"m": "dangling"} if dangling else {}
    )


# --------------------------------------------------------------------------- short allocations
@pytest.mark.parametrize(
    ("decl", "size", "line", "lengths"),
    [
        ("int *", 3, "m[0] = 1;", [0]),
        ("int *", 0, "m[0] = 1;", [0]),
        ("Id *", 3, "m[0] = 1;", [0]),
        ("struct Msg **", 4, "m[0] = 0;", [0]),
        ("struct Msg *", 0, "m[0].tag = 1;", [0]),
        ("struct Msg *", 8, "m[0].tag = 1;", []),  # the bytes written are allocated
        ("int (*)[4]", 8, "m[0][1] = 1;", []),
        ("Opaque *", 8, "m[0] = 1;", []),
        ("int *", 4, "m[0] = 1;", []),
    ],
)
def test_an_allocation_smaller_than_one_element_bounds_scalars_only(
    decl: str, size: int, line: str, lengths: list[int]
) -> None:
    sizes = {
        "sizeof(int)": "4",
        "sizeof(Id)": "4",
        "sizeof(struct Msg *)": "8",
        "sizeof(struct Msg)": "64",
        "sizeof(Opaque)": "64",
        "sizeof(int [4])": "16",
    }
    monitor = _monitor(line, sizes)
    _allocated(monitor, size)
    assert [w.length for w in _run(monitor, _frame(decl))] == lengths


@pytest.mark.parametrize("decl", ["int [0]", "int []"])
def test_gnu_zero_length_arrays_are_never_judged(decl: str) -> None:
    answers = {"m": "{}", "sizeof(m) / sizeof((m)[0])": "0"}
    assert _run(_monitor("m[1] = 1;", answers), _frame(decl, None)) == []
