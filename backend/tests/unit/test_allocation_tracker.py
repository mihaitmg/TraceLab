"""Allocation tracking (sizes, sites, realloc) over a scripted debugger."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

import pytest

from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.context import StopContext
from tracelab.analysis.memory_access import analyze_line
from tracelab.analysis.scope_filter import ScopeFilter
from tracelab.config import Settings
from tracelab.contracts.snapshot import AllocationSite
from tracelab.dwarf.type_resolver import TypeResolver
from tracelab.gdb.frames import FrameSnapshot, FrameVar
from tracelab.inspect.allocation_tracker import AllocationTracker
from tracelab.inspect.context import Inspectors
from tracelab.inspect.snapshot_builder import build_inspectors

_LINES = [""] * 12 + [
    "    Link *l = malloc(sizeof(Link));",  # 13
    "    p->buf = realloc(f(p), 8);",  # 14
    "    p->buf = realloc(p->buf, n);",  # 15
    "    p->buf = realloc(p->buf, 4 * k);",  # 16
]
SOURCE = "\n".join(_LINES) + "\n"
MALLOC_LINE, HIDDEN_LINE, REALLOC_LINE, NULLABLE_LINE = 13, 14, 15, 16
OLD, NEW = "0x405030", "0x405260"
STACK = ("main", "make_link")


class Scripted:
    def __init__(self, answers: Mapping[str, str]) -> None:
        self.answers = dict(answers)

    def evaluate(self, expr: str) -> str | None:
        return self.answers.get(expr)

    def evaluate_many(self, exprs: Iterable[str]) -> dict[str, str | None]:
        return {e: self.answers.get(e) for e in exprs}

    def evaluate_int(self, expr: str) -> int | None:
        raw = self.answers.get(expr)
        return int(raw) if raw is not None and raw.isdigit() else None

    def read_memory_many(
        self, ranges: Sequence[tuple[int, int]]
    ) -> dict[tuple[int, int], bytes | None]:
        return dict.fromkeys(ranges)


def make(answers: Mapping[str, str]) -> tuple[Inspectors, AllocationTracker]:
    source = CSourceIndex(SOURCE)
    ins = build_inspectors(
        Settings(workspace_root=Path("/nonexistent")),
        source,
        ScopeFilter(source),
        Scripted(answers),
        TypeResolver(lambda _name: ""),
    )
    return ins, AllocationTracker(ins)


def stop(*variables: FrameVar) -> FrameSnapshot:
    return FrameSnapshot(call_stack=STACK, variables=variables, callers=())


def var(name: str, type_: str, value: str) -> FrameVar:
    return FrameVar(name, type_, value, 0, "make_link")


def capture(ins: Inspectors, tracker: AllocationTracker, line: int, frame: FrameSnapshot) -> None:
    ctx = StopContext(func="make_link", line=line, call_stack=STACK)
    tracker.capture(frame, ctx, analyze_line(ins.source.clean_line(line)).allocations)


def test_tracker_records_site_and_size() -> None:
    ins, tracker = make({"sizeof(Link)": "16"})
    capture(ins, tracker, MALLOC_LINE, stop())
    tracker.resolve(stop(var("l", "Link *", NEW)), 6)
    block = ins.heap.get(NEW)
    assert block is not None
    assert block.allocation == AllocationSite(line=13, function="make_link", size=16, step=6)
    assert ins.heap.proven_size(NEW) == 16
    assert ins.heap.exact


def test_tracker_ignores_a_failed_allocation() -> None:
    ins, tracker = make({"sizeof(Link)": "16"})
    capture(ins, tracker, MALLOC_LINE, stop())
    tracker.resolve(stop(var("l", "Link *", "0x0")), 6)
    assert ins.heap.blocks() == []


def test_tracker_releases_old_block_when_realloc_moves() -> None:
    ins, tracker = make({"p->buf": OLD, "n": "256"})
    ins.heap.record_allocation(OLD, 16, AllocationSite(line=9, function="main", size=16, step=2))
    capture(ins, tracker, REALLOC_LINE, stop())
    tracker.resolve(stop(var("p->buf", "char *", NEW)), 7)
    old = ins.heap.get(OLD)
    assert old is not None
    assert old.is_released
    assert old.freed_via == "realloc"
    assert ins.heap.proven_size(NEW) == 256
    stats = ins.heap.stats("complete")
    assert (stats.total_allocs, stats.total_frees) == (2, 1)
    assert ins.heap.exact


def test_tracker_handles_realloc_in_place_as_free_plus_alloc() -> None:
    ins, tracker = make({"p->buf": OLD, "n": "256"})
    ins.heap.record_allocation(OLD, 16, AllocationSite(line=9, function="main", size=16, step=2))
    capture(ins, tracker, REALLOC_LINE, stop())
    tracker.resolve(stop(var("p->buf", "char *", OLD)), 7)
    assert ins.heap.proven_size(OLD) == 256
    assert not ins.heap.is_released(OLD)
    stats = ins.heap.stats("complete")
    assert (stats.total_allocs, stats.total_frees, stats.live_blocks) == (2, 1, 1)


def test_tracker_leaves_old_block_alone_when_realloc_fails() -> None:
    ins, tracker = make({"p->buf": OLD, "n": "256"})
    ins.heap.record_allocation(OLD, 16, AllocationSite(line=9, function="main", size=16, step=2))
    capture(ins, tracker, REALLOC_LINE, stop())
    tracker.resolve(stop(var("p->buf", "char *", "0x0")), 7)
    assert ins.heap.proven_size(OLD) == 16
    assert ins.heap.stats("complete").total_frees == 0


def test_tracker_treats_realloc_of_null_like_malloc() -> None:
    ins, tracker = make({"p->buf": "0x0", "n": "256"})
    capture(ins, tracker, REALLOC_LINE, stop())
    tracker.resolve(stop(var("p->buf", "char *", NEW)), 7)
    assert ins.heap.proven_size(NEW) == 256
    assert ins.heap.stats("complete").total_frees == 0
    assert ins.heap.exact


def test_tracker_marks_inexact_when_realloc_source_unknown() -> None:
    ins, tracker = make({})
    capture(ins, tracker, HIDDEN_LINE, stop())
    assert not ins.heap.exact
    assert ins.heap.inexact_reason is not None
    assert f"line {HIDDEN_LINE}" in ins.heap.inexact_reason


def test_tracker_marks_inexact_when_realloc_old_pointer_not_evaluated() -> None:
    ins, tracker = make({"n": "256"})  # ``p->buf`` has no answer
    capture(ins, tracker, REALLOC_LINE, stop())
    assert not ins.heap.exact


def test_tracker_marks_inexact_when_realloc_size_is_unknown() -> None:
    ins, tracker = make({"p->buf": OLD})  # ``4 * k`` has no answer
    ins.heap.record_allocation(OLD, 16, AllocationSite(line=9, function="main", size=16, step=2))
    capture(ins, tracker, NULLABLE_LINE, stop())
    tracker.resolve(stop(var("p->buf", "char *", NEW)), 7)
    assert not ins.heap.exact
    assert ins.heap.get(NEW) is None


class Failing(Scripted):
    def evaluate_many(self, exprs: Iterable[str]) -> dict[str, str | None]:
        raise RuntimeError("debugger reply could not be parsed")


def test_tracker_marks_inexact_when_a_pending_realloc_cannot_be_resolved() -> None:
    ins, tracker = make({"p->buf": OLD, "n": "256"})
    capture(ins, tracker, REALLOC_LINE, stop())
    ins.evaluator = Failing({})
    with pytest.raises(RuntimeError):
        tracker.resolve(stop(), 7)
    assert ins.heap.inexact_reason == "realloc result could not be resolved"
