"""Real-time memory-safety verdicts over a scripted debugger (no gcc/gdb)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

import pytest

from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.context import StopContext
from tracelab.analysis.scope_filter import ScopeFilter
from tracelab.config import Settings
from tracelab.contracts.snapshot import AllocationSite
from tracelab.dwarf.type_resolver import TypeResolver
from tracelab.gdb.frames import CallerScope, FrameSnapshot, FrameVar
from tracelab.inspect.context import Inspectors
from tracelab.inspect.memory_safety import MemorySafetyMonitor

from .crawl_fakes import inspectors_with_crawler

SOURCE = """\
struct Cell { int id; struct Cell *next; };
int main(void) {
    struct Cell *gone = 0;
    int stale = gone->id;
    stale = 0;
    int scores[4];
    int total = scores[k];
    int *buf = malloc(n * sizeof(int));
    buf[3] = 1;
    int deep = gone->next->next->id;
    walk(gone);
    for (int i = 0; i < 4; i++) scores[i] = 0;
    scores[k++] = 1;
    total = tab[k++]->id;
    total = tab[next()]->id;
    total = scores[(*fn)()];
    if (k < 4) scores[k] = 0;
    if (k <= 4 && scores[k] > 0) total = 1;
    if (alive && gone->id == 1) total = 1;
    if (gone != NULL && gone->id == 1) total = 1;
    if (gone->id && scores[k]) total = 1;
    if (k < 4 ||
        scores[k] > 0)
        total = 1;
    for (gone = fresh; gone; gone = gone->next)
        walk(gone);
    for (; gone; gone = gone->next) {
        walk(gone);
    }
    total = 2;
    for (gone = fresh; gone->id; gone = fresh)
        walk(gone);
    for (; gone->id; total++)
        walk(gone);
    gone = fresh; total = gone->id; scores[k] = gone->id;
    return 0;
}
"""
UAF_LINE, CLEAR_LINE, OOB_LINE, ALLOC_LINE, HEAP_LINE, DEEP_LINE, CALL_LINE = 4, 5, 7, 8, 9, 10, 11
LOOP_LINE, STEP_LINE = 12, 13
SIDE_EFFECT_LINES = (14, 15, 16)
GUARDED_WRITE, GUARDED_READ, GUARDED_FREED, NULL_CHECKED = 17, 18, 19, 20
UNPROVEN_READ, SPLIT_READ = 21, 23
FOR_LINE, FOR_BODY, BARE_FOR_LINE = 25, 26, 27
PAST_LOOPS, MOVING_TEST, STILL_TEST = 30, 31, 33
REBOUND_LINE = 35

CELL_PTYPE = "type = struct Cell {\n    int id;\n    struct Cell *next;\n}"
A, B = "0x405030", "0x405060"


class ScriptedEvaluator:
    """Answers from a fixed table and records every expression sent to "GDB"."""

    def __init__(self, answers: Mapping[str, str] | None = None) -> None:
        self.answers = dict(answers or {})
        self.sent: list[str] = []

    def evaluate(self, expr: str) -> str | None:
        return self.evaluate_many([expr]).get(expr)

    def evaluate_many(self, exprs: Iterable[str]) -> dict[str, str | None]:
        ordered = list(exprs)
        self.sent.extend(ordered)
        return {e: self.answers.get(e) for e in ordered}

    def evaluate_int(self, expr: str) -> int | None:
        raw = self.evaluate(expr)
        return int(raw) if raw is not None and raw.lstrip("-").isdigit() else None

    def read_memory_many(
        self, ranges: Sequence[tuple[int, int]]
    ) -> dict[tuple[int, int], bytes | None]:
        return dict.fromkeys(ranges)


def _ptype(name: str) -> str:
    return CELL_PTYPE if name.strip() == "struct Cell" else ""


def make(answers: Mapping[str, str] | None = None) -> tuple[Inspectors, ScriptedEvaluator]:
    source = CSourceIndex(SOURCE)
    evaluator = ScriptedEvaluator(answers)
    ins = inspectors_with_crawler(
        Settings(workspace_root=Path("/nonexistent")),
        source,
        ScopeFilter(source),
        evaluator,
        TypeResolver(_ptype),
    )
    return ins, evaluator


def var(name: str, type_: str, value: str | None, level: int = 0) -> FrameVar:
    return FrameVar(name, type_, value, level, "main")


def frame(
    *variables: FrameVar, stack: tuple[str, ...] = ("main",), callers: tuple[CallerScope, ...] = ()
) -> FrameSnapshot:
    return FrameSnapshot(call_stack=stack, variables=variables, callers=callers)


def ctx(line: int, stack: tuple[str, ...] = ("main",)) -> StopContext:
    return StopContext(func=stack[-1], line=line, call_stack=stack)


# --------------------------------------------------------------------------- use after free
def test_reading_through_a_freed_pointer_warns_and_taints_the_destination() -> None:
    ins, gdb = make()
    ins.heap.ensure(A, "struct Cell", 1)
    ins.heap.mark_freed(A, 2, freed_by="gone")
    monitor = MemorySafetyMonitor(ins)
    gone = var("gone", "struct Cell *", A)

    before = frame(gone)
    report = monitor.observe(before, ctx(UAF_LINE))
    assert report.leaf["gone"].kind == "dangling"
    assert report.leaf["gone"].address == A
    assert report.leaf["gone"].freed_via == "free"
    assert not report.warnings

    monitor.prepare(before, ctx(UAF_LINE))
    after = frame(gone, var("stale", "int", "1029"))
    report = monitor.observe(after, ctx(CLEAR_LINE))
    (warning,) = report.warnings
    assert warning.model_dump(exclude_none=True) == {
        "kind": "use_after_free",
        "access": "read",
        "line": UAF_LINE,
        "function": "main",
        "expression": "gone->id",
        "pointer": "gone",
        "address": A,
        "freed_via": "free",
        "target": "stale",
    }
    assert report.leaf["stale"].kind == "uaf_read"
    assert report.leaf["stale"].expression == "gone->id"
    assert gdb.sent == []  # the pointer value came with the frame's variables


def test_an_access_through_a_pointer_the_line_rebinds_first_is_never_judged() -> None:
    """``gone = fresh; total = gone->id;``: the stop before the line still sees ``gone``
    pointing at the freed block, but the read goes through ``fresh``."""
    ins, _ = make()
    ins.heap.ensure(A, "struct Cell", 1)
    ins.heap.mark_freed(A, 2, freed_by="gone")
    monitor = MemorySafetyMonitor(ins)
    before = frame(var("gone", "struct Cell *", A), var("fresh", "struct Cell *", B))

    monitor.prepare(before, ctx(REBOUND_LINE))
    report = monitor.observe(before, ctx(REBOUND_LINE + 1))
    assert report.warnings == []
    assert "total" not in report.leaf


def test_a_taint_lasts_until_the_variable_is_assigned_again() -> None:
    ins, _ = make()
    ins.heap.mark_freed(A, 1, freed_by="gone")
    monitor = MemorySafetyMonitor(ins)
    gone, stale = var("gone", "struct Cell *", A), var("stale", "int", "1029")

    monitor.prepare(frame(gone), ctx(UAF_LINE))
    monitor.observe(frame(gone, stale), ctx(CLEAR_LINE))
    monitor.prepare(frame(gone, stale), ctx(CLEAR_LINE))  # stale = 0;
    report = monitor.observe(frame(gone, var("stale", "int", "0")), ctx(6))
    assert "stale" not in report.leaf
    assert report.leaf["gone"].kind == "dangling"
    assert not report.warnings


def test_a_taint_ends_with_its_frame() -> None:
    ins, _ = make()
    ins.heap.mark_freed(A, 1, freed_by="gone")
    monitor = MemorySafetyMonitor(ins)
    inner = ("main", "probe")
    gone = var("gone", "struct Cell *", A)
    monitor.prepare(frame(gone, stack=inner), ctx(UAF_LINE, inner))
    report = monitor.observe(
        frame(gone, var("stale", "int", "7"), stack=inner), ctx(CLEAR_LINE, inner)
    )
    assert report.leaf["stale"].kind == "uaf_read"

    monitor.observe(frame(stack=("main",)), ctx(CALL_LINE))  # probe() returned
    again = monitor.observe(
        frame(gone, var("stale", "int", "7"), stack=inner), ctx(CLEAR_LINE, inner)
    )
    assert "stale" not in again.leaf


def test_tcache_released_blocks_and_suspended_callers_are_reported() -> None:
    ins, _ = make()
    ins.heap.mark_freed(A, 1)  # tcache metadata, no observed free()
    monitor = MemorySafetyMonitor(ins)
    caller = CallerScope(0, "main", CALL_LINE, (var("gone", "struct Cell *", A),))
    report = monitor.observe(
        frame(var("cell", "struct Cell *", B), stack=("main", "walk"), callers=(caller,)),
        ctx(2, ("main", "walk")),
    )
    assert report.leaf == {}
    assert report.callers[0]["gone"].kind == "dangling"
    assert report.callers[0]["gone"].freed_via == "tcache"


def test_a_released_address_handed_out_again_is_live() -> None:
    ins, _ = make()
    ins.heap.mark_freed(A, 1, freed_by="old")
    monitor = MemorySafetyMonitor(ins)
    reused = frame(var("n", "int", "4"), var("buf", "int *", A))
    # The allocator journal reports the reuse: a fresh, tracked lifecycle.
    ins.heap.record_allocation(
        A, 16, AllocationSite(line=ALLOC_LINE, function="main", size=16, step=2)
    )
    block = ins.heap.get(A)
    assert block is not None
    assert not block.is_released
    assert ins.heap.proven_size(A) == 16
    assert monitor.observe(reused, ctx(HEAP_LINE)).leaf == {}


# --------------------------------------------------------------------------- out of bounds
@pytest.mark.parametrize(("k", "flagged"), [(3, False), (4, True), (-1, True)])
def test_fixed_array_subscripts_are_checked_against_dwarf_bounds(k: int, flagged: bool) -> None:
    ins, gdb = make()
    monitor = MemorySafetyMonitor(ins)
    before = frame(var("scores", "int [4]", None), var("k", "int", str(k)))
    monitor.prepare(before, ctx(OOB_LINE))
    report = monitor.observe(frame(*before.variables, var("total", "int", "0")), ctx(ALLOC_LINE))
    if flagged:
        (warning,) = report.warnings
        assert (warning.kind, warning.access, warning.index, warning.length) == (
            "out_of_bounds",
            "read",
            k,
            4,
        )
        assert warning.target == "total"
        assert report.leaf["total"].kind == "oob_read"
    else:
        assert report.warnings == []
        assert report.leaf == {}
    assert gdb.sent == []


def test_an_index_the_line_assigns_is_never_judged_before_it_runs() -> None:
    """``for (int i = 0; …) scores[i]``: before the line ``i`` is garbage."""
    ins, gdb = make()
    monitor = MemorySafetyMonitor(ins)
    before = frame(var("scores", "int [4]", None), var("i", "int", "32767"))
    monitor.prepare(before, ctx(LOOP_LINE))
    assert monitor.observe(before, ctx(STEP_LINE)).warnings == []
    assert gdb.sent == []


def test_a_stepped_index_is_judged_with_its_value_before_the_line() -> None:
    ins, _ = make()
    monitor = MemorySafetyMonitor(ins)
    before = frame(var("scores", "int [4]", None), var("k", "int", "4"))
    monitor.prepare(before, ctx(STEP_LINE))  # scores[k++] = 1;
    (warning,) = monitor.observe(before, ctx(STEP_LINE + 1)).warnings
    assert (warning.kind, warning.index, warning.length) == ("out_of_bounds", 4, 4)


def test_heap_subscripts_are_checked_against_the_journaled_allocation_size() -> None:
    ins, gdb = make({"sizeof(int)": "4"})
    monitor = MemorySafetyMonitor(ins)
    n = var("n", "int", "3")
    # The allocator journal reports the exact requested size: no size evaluation.
    ins.heap.record_allocation(
        B, 12, AllocationSite(line=ALLOC_LINE, function="main", size=12, step=2)
    )
    assert gdb.sent == []

    allocated = frame(n, var("buf", "int *", B))
    monitor.observe(allocated, ctx(HEAP_LINE))
    monitor.prepare(allocated, ctx(HEAP_LINE))  # buf[3] = 1;
    (warning,) = monitor.observe(allocated, ctx(DEEP_LINE)).warnings
    assert (warning.kind, warning.access, warning.expression) == (
        "out_of_bounds",
        "write",
        "buf[3]",
    )
    assert (warning.index, warning.length, warning.target) == (3, 3, None)


def test_oob_uses_ledger_proven_size() -> None:
    ins, _ = make({"sizeof(int)": "4"})
    ins.heap.record_allocation(
        B, 12, AllocationSite(line=ALLOC_LINE, function="main", size=12, step=1)
    )
    monitor = MemorySafetyMonitor(ins)
    allocated = frame(var("buf", "int *", B))
    monitor.prepare(allocated, ctx(HEAP_LINE))  # buf[3] = 1;
    (warning,) = monitor.observe(allocated, ctx(DEEP_LINE)).warnings
    assert (warning.kind, warning.index, warning.length) == ("out_of_bounds", 3, 3)


def test_a_heap_buffer_without_a_captured_size_is_never_judged() -> None:
    ins, _ = make()
    monitor = MemorySafetyMonitor(ins)
    ins.bounds.remember(B, 2)  # an inferred length is not proof
    allocated = frame(var("buf", "int *", B))
    monitor.prepare(allocated, ctx(HEAP_LINE))
    assert monitor.observe(allocated, ctx(DEEP_LINE)).warnings == []


# --------------------------------------------------------------------------- guarded accesses
@pytest.mark.parametrize(
    ("line", "condition", "holds", "kinds"),
    [
        (GUARDED_WRITE, "(k < 4) != 0", "0", []),
        (GUARDED_READ, "(k <= 4) != 0", "1", ["out_of_bounds"]),
        (GUARDED_FREED, "(alive) != 0", "0", []),
        (NULL_CHECKED, "(gone != NULL) != 0", "1", ["use_after_free"]),
        (SPLIT_READ, "(k < 4) != 0", "0", ["out_of_bounds"]),  # read because ``k < 4`` is false
        (SPLIT_READ, "(k < 4) != 0", "1", []),
    ],
)
def test_a_guarded_access_is_reported_only_when_its_guard_lets_it_run(
    line: int, condition: str, holds: str, kinds: list[str]
) -> None:
    ins, gdb = make({condition: holds})
    ins.heap.mark_freed(A, 1, freed_by="gone")
    monitor = MemorySafetyMonitor(ins)
    before = frame(
        var("scores", "int [4]", None), var("k", "int", "4"), var("gone", "struct Cell *", A)
    )
    monitor.prepare(before, ctx(line))
    assert [w.kind for w in monitor.observe(before, ctx(line + 1)).warnings] == kinds
    assert gdb.sent == [condition]


def test_a_guard_that_reads_memory_proves_nothing() -> None:
    ins, gdb = make({"(gone->id) != 0": "1"})
    monitor = MemorySafetyMonitor(ins)
    before = frame(
        var("scores", "int [4]", None), var("k", "int", "4"), var("gone", "struct Cell *", A)
    )
    monitor.prepare(before, ctx(UNPROVEN_READ))
    assert monitor.observe(before, ctx(UNPROVEN_READ + 1)).warnings == []
    assert gdb.sent == []


def test_guards_cost_nothing_while_the_access_is_valid() -> None:
    ins, gdb = make()
    monitor = MemorySafetyMonitor(ins)
    before = frame(var("scores", "int [4]", None), var("k", "int", "3"))
    monitor.prepare(before, ctx(GUARDED_WRITE))
    assert monitor.observe(before, ctx(GUARDED_READ)).warnings == []
    assert gdb.sent == []


def _warnings_on_for(previous: int | None, line: int, stack: tuple[str, ...] = ("main",)) -> int:
    """Warnings of the ``for`` at ``line`` when the frame stopped at ``previous`` before it."""
    ins, _ = make()
    ins.heap.mark_freed(A, 1, freed_by="gone")
    monitor = MemorySafetyMonitor(ins)
    before = frame(var("gone", "struct Cell *", A), stack=stack)
    if previous is not None:
        monitor.prepare(before, ctx(previous, stack))
        monitor.observe(before, ctx(line, stack))
    monitor.prepare(before, ctx(line, stack))
    return len(monitor.observe(before, ctx(FOR_BODY, stack)).warnings)


def test_the_step_of_a_loop_is_judged_once_the_loop_has_turned() -> None:
    """``gone = gone->next`` runs after the body only: on entry ``gone`` is still stale."""
    assert _warnings_on_for(None, FOR_LINE) == 0
    assert _warnings_on_for(CLEAR_LINE, FOR_LINE) == 0
    assert _warnings_on_for(FOR_BODY, FOR_LINE) == 1  # the body freed it
    assert _warnings_on_for(CLEAR_LINE, BARE_FOR_LINE) == 0
    assert _warnings_on_for(BARE_FOR_LINE + 1, BARE_FOR_LINE) == 1
    # ``while (1) { for (...) ... }`` enters the inner loop again from below it.
    assert _warnings_on_for(PAST_LOOPS, FOR_LINE) == 0


def test_the_test_of_a_loop_reads_what_its_start_or_step_just_assigned() -> None:
    assert _warnings_on_for(None, MOVING_TEST) == 0
    assert _warnings_on_for(MOVING_TEST + 1, MOVING_TEST) == 0
    assert _warnings_on_for(None, STILL_TEST) == 1


def test_a_call_made_by_the_body_is_not_where_the_loop_came_from() -> None:
    """Stepping back from ``walk`` (line 1, above the loop) the frame was in the body."""
    ins, _ = make()
    ins.heap.mark_freed(A, 1, freed_by="gone")
    monitor = MemorySafetyMonitor(ins)
    here = frame(var("gone", "struct Cell *", A))
    callee = frame(stack=("main", "walk"))
    monitor.prepare(here, ctx(FOR_BODY))
    monitor.observe(callee, ctx(1, ("main", "walk")))
    monitor.prepare(callee, ctx(1, ("main", "walk")))
    monitor.observe(here, ctx(FOR_LINE))
    monitor.prepare(here, ctx(FOR_LINE))
    assert len(monitor.observe(here, ctx(FOR_BODY)).warnings) == 1


def test_a_new_call_of_the_same_function_enters_its_loop_afresh() -> None:
    ins, _ = make()
    ins.heap.mark_freed(A, 1, freed_by="gone")
    monitor = MemorySafetyMonitor(ins)
    stack = ("main", "walk")
    here = frame(var("gone", "struct Cell *", A), stack=stack)
    monitor.prepare(here, ctx(FOR_BODY, stack))
    monitor.observe(frame(), ctx(CALL_LINE))  # the frame returned
    monitor.prepare(here, ctx(FOR_LINE, stack))
    assert monitor.observe(here, ctx(FOR_BODY, stack)).warnings == []


# --------------------------------------------------------------------------- null guard
def test_nested_bases_are_never_built_on_a_null_pointer() -> None:
    ins, gdb = make({"gone->next": "0x0"})
    monitor = MemorySafetyMonitor(ins)
    live = frame(var("gone", "struct Cell *", A))
    monitor.prepare(live, ctx(DEEP_LINE))  # int deep = gone->next->next->id;
    assert gdb.sent == ["gone->next"]
    assert monitor.observe(live, ctx(CALL_LINE)).warnings == []


@pytest.mark.parametrize("line", SIDE_EFFECT_LINES)
def test_an_access_with_side_effects_is_never_evaluated(line: int) -> None:
    """GDB would step ``k`` or run ``next`` in the traced program itself."""
    ins, gdb = make()
    monitor = MemorySafetyMonitor(ins)
    table = var("tab", "struct Cell *[4]", None)
    scores = var("scores", "int [4]", "{1, 2, 3, 4}")
    monitor.prepare(frame(table, scores, var("k", "int", "1")), ctx(line))
    assert not [expr for expr in gdb.sent if "++" in expr or "()" in expr]


def test_nested_bases_are_followed_level_by_level() -> None:
    ins, gdb = make({"gone->next": B, "gone->next->next": "0x405090"})
    ins.heap.mark_freed("0x405090", 1, freed_by="spare")
    monitor = MemorySafetyMonitor(ins)
    live = frame(var("gone", "struct Cell *", A))
    monitor.prepare(live, ctx(DEEP_LINE))
    assert gdb.sent == ["gone->next", "gone->next->next"]
    (warning,) = monitor.observe(live, ctx(CALL_LINE)).warnings
    assert (warning.expression, warning.pointer, warning.target) == (
        "gone->next->next->id",
        "gone->next->next",
        "deep",
    )


def test_locals_whose_scope_has_not_begun_are_ignored() -> None:
    ins, gdb = make()
    monitor = MemorySafetyMonitor(ins)
    monitor.prepare(frame(), ctx(UAF_LINE))  # ``gone`` is not a visible variable here
    assert gdb.sent == []
    assert monitor.observe(frame(), ctx(CLEAR_LINE)).warnings == []
