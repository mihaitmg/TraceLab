"""SnapshotBuilder wiring without a debugger: exactness gates, free tracking, leak pass."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Literal

import pytest

from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.context import StopContext
from tracelab.analysis.scope_filter import ScopeFilter
from tracelab.config import Settings
from tracelab.contracts.protocol import TraceMode
from tracelab.contracts.snapshot import (
    AllocationSite,
    ArraySnapshot,
    ExecutionSnapshot,
    GraphEdge,
    GraphNode,
    GraphSnapshot,
    LeakSite,
    LogicalGraphPayload,
    ValueOrigin,
)
from tracelab.dwarf.type_resolver import TypeResolver
from tracelab.gdb.errors import TraceCancelled
from tracelab.gdb.frames import FrameSnapshot
from tracelab.gdb.session import StopLocation
from tracelab.heap.journal import EventKind, JournalBatch, JournalEvent, LostFlag
from tracelab.inspect.classifier import ClassifiedFrame
from tracelab.inspect.context import StepFrame
from tracelab.inspect.leak_detector import LeakReport, PreviousStop
from tracelab.inspect.leak_evidence import StopEvidence
from tracelab.inspect.snapshot_builder import (
    SnapshotBuilder,
    _surviving_level,
    merge_leaked_cards,
)

from .crawl_fakes import inspectors_with_crawler

SOURCE = """\
#include <stdlib.h>
static void drop(int *p) { free(p); }
static int *pick(int *p) { return p; }
static void (*hook)(int *) = drop;
int main(void) {
    int *p = malloc(sizeof(int));
    drop(p);
    (*hook)(p);
    free(pick(p));
    pick(realloc(p, 8));
    p = realloc(p, 16);
    free(p);
    return 0;
}
"""
NodeStatus = Literal["active", "freed", "leaked"]
LINES = {text.strip(): n for n, text in enumerate(SOURCE.splitlines(), start=1)}
BLOCK = "0x4052a0"


class FakeEvaluator:
    def __init__(self) -> None:
        self.values: dict[str, str | None] = {}
        self.error: Exception | None = None
        self.sent: list[str] = []
        self.reads: list[tuple[int, int]] = []

    def evaluate(self, expr: str) -> str | None:
        return self.values.get(expr)

    def evaluate_many(self, exprs: Iterable[str]) -> dict[str, str | None]:
        if self.error is not None:
            raise self.error
        listed = list(exprs)
        self.sent.extend(listed)
        return {e: self.values.get(e) for e in listed}

    def evaluate_int(self, expr: str) -> int | None:
        return None

    def read_memory_many(
        self, ranges: Sequence[tuple[int, int]]
    ) -> dict[tuple[int, int], bytes | None]:
        self.reads.extend(ranges)
        return dict.fromkeys(ranges)


class QuietJournal:
    """An attached allocator journal; tests queue the events of the next read."""

    def __init__(self) -> None:
        self.pending: list[JournalEvent] = []

    def read_new(self) -> JournalBatch:
        events, self.pending = tuple(self.pending), []
        return JournalBatch(events=events, attached=True, lost=LostFlag(0), corrupt=None)


_DEFAULT = QuietJournal()


def _builder(
    mode: TraceMode = "into", journal: QuietJournal | None = _DEFAULT, code: str = SOURCE
) -> tuple[SnapshotBuilder, FakeEvaluator]:
    source = CSourceIndex(code)
    evaluator = FakeEvaluator()
    ins = inspectors_with_crawler(
        Settings(workspace_root=Path("/nonexistent")),
        source,
        ScopeFilter(source),
        evaluator,
        TypeResolver(lambda _: ""),
        mode=mode,
        journal=QuietJournal() if journal is _DEFAULT else journal,
    )
    return SnapshotBuilder(ins), evaluator


def _stop_at(builder: SnapshotBuilder, text: str, step: int = 1) -> ExecutionSnapshot:
    line = LINES[text]
    location = StopLocation(func="main", file="target.c", fullname="/w/target.c", line=line)
    frame = FrameSnapshot(call_stack=("main",), variables=())
    return builder.build(frame, location, step=step, source_file="target.c")


def _step_over(builder: SnapshotBuilder, text: str) -> str | None:
    _stop_at(builder, text)
    builder.record_pending_accesses()
    return builder.ins.heap.inexact_reason


# --------------------------------------------------------------------------- lifted gates
@pytest.mark.parametrize(
    ("mode", "text"),
    [
        ("over", "drop(p);"),
        ("into", "drop(p);"),
        ("into", "(*hook)(p);"),
        ("into", "free(pick(p));"),
        ("into", "pick(realloc(p, 8));"),
        ("into", "p = realloc(p, 16);"),
        ("into", "free(p);"),
    ],
)
def test_journal_covered_lines_keep_the_ledger_exact(mode: TraceMode, text: str) -> None:
    builder, _ = _builder(mode=mode)
    assert _step_over(builder, text) is None
    assert builder.ins.heap.roots_hidden_reason is None


# --------------------------------------------------------------------------- journal replay
def test_journaled_free_marks_the_block_freed_without_any_evaluation() -> None:
    journal = QuietJournal()
    builder, evaluator = _builder(journal=journal)
    site = AllocationSite(line=6, function="main", size=4, step=1)
    builder.ins.heap.record_allocation(BLOCK, 4, site)
    _stop_at(builder, "free(p);", step=1)
    journal.pending = [
        JournalEvent(
            kind=EventKind.FREE, failed=False, result=0, arg=int(BLOCK, 16), size=0, caller=0
        )
    ]
    _stop_at(builder, "return 0;", step=2)
    assert builder.ins.heap.is_released(BLOCK)
    assert builder.ins.heap.exact
    assert "p" not in evaluator.sent  # the free() argument is never evaluated


def test_uninstrumented_trace_reports_untracked() -> None:
    builder, _ = _builder(journal=None)
    snap = _stop_at(builder, "drop(p);")
    assert snap.heap is not None
    assert snap.heap.leak_check == "untracked"
    assert builder.ins.heap.inexact_reason == "allocation journal unavailable"


def test_exit_report_drains_the_journal_first() -> None:
    journal = QuietJournal()
    builder, _ = _builder(journal=journal)
    builder.ins.heap.record_allocation(
        BLOCK, 16, AllocationSite(line=6, function="main", size=16, step=1)
    )
    journal.pending = [
        JournalEvent(
            kind=EventKind.FREE, failed=False, result=0, arg=int(BLOCK, 16), size=0, caller=0
        )
    ]
    report = builder.exit_report(step=3)
    assert report is not None
    assert report.lost_blocks == 0
    assert builder.ins.heap.is_released(BLOCK)


# --------------------------------------------------------------------------- leak pass
def test_every_snapshot_carries_heap_stats() -> None:
    builder, _ = _builder()
    snap = _stop_at(builder, "drop(p);")
    assert snap.heap is not None
    assert snap.heap.leak_check == "complete"


def test_failed_leak_pass_reports_inconclusive(monkeypatch: pytest.MonkeyPatch) -> None:
    builder, _ = _builder()

    def explode(*_: object) -> None:
        raise RuntimeError("leak pass bug")

    monkeypatch.setattr(builder.leaks, "judge", explode)
    snap = _stop_at(builder, "drop(p);")
    assert snap.heap is not None
    assert snap.heap.leak_check == "inconclusive"
    assert snap.memory_warnings == []


def test_leak_pass_abort_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    builder, _ = _builder()

    def abort(*_: object) -> None:
        raise TraceCancelled("client went away")

    monkeypatch.setattr(builder.leaks, "judge", abort)
    with pytest.raises(TraceCancelled):
        _stop_at(builder, "drop(p);")


def test_leak_pass_judges_against_the_stop_before(monkeypatch: pytest.MonkeyPatch) -> None:
    builder, _ = _builder()
    seen: list[int | None] = []
    judge = builder.leaks.judge

    def spy(stop: StopEvidence, step: StepFrame, previous: PreviousStop | None) -> LeakReport:
        seen.append(previous.ctx.line if previous is not None else None)
        return judge(stop, step, previous)

    monkeypatch.setattr(builder.leaks, "judge", spy)
    _stop_at(builder, "drop(p);", step=1)
    _stop_at(builder, "(*hook)(p);", step=2)
    _stop_at(builder, "free(p);", step=3)
    assert seen == [None, LINES["drop(p);"], LINES["(*hook)(p);"]]


def test_exit_report_without_live_blocks_reads_nothing() -> None:
    builder, evaluator = _builder()
    site = AllocationSite(line=6, function="main", size=16, step=1)
    builder.ins.heap.record_allocation(BLOCK, 16, site)
    builder.ins.heap.mark_leaked(BLOCK, LeakSite(line=7, function="main", step=2, kind="definite"))
    report = builder.exit_report(step=3)
    assert report is not None
    assert (report.lost_bytes, report.lost_blocks, report.still_reachable_blocks) == (16, 1, 0)
    assert (evaluator.sent, evaluator.reads) == ([], [])


def test_exit_report_needs_an_exact_ledger() -> None:
    builder, _ = _builder()
    builder.ins.heap.mark_inexact("test")
    assert builder.exit_report(step=3) is None


# --------------------------------------------------------------------------- leaked cards
def _node(addr: str, status: NodeStatus = "active") -> GraphNode:
    return GraphNode(id=addr, type="struct S", label="S", status=status, fields={}, is_active=True)


def test_merge_leaked_cards_retags_crawled_blocks_and_appends_missing_cards() -> None:
    live, lost, old = "0x405010", "0x405030", "0x405050"
    graph = GraphSnapshot(
        nodes=[_node(live), _node(lost)],
        edges=[GraphEdge(source=lost, target=live, label="next")],
    )
    site = LeakSite(line=9, function="main", step=4, kind="definite", holder="p")
    cards = [
        _node(lost, "leaked").model_copy(update={"is_active": False, "leak": site}),
        _node(old, "leaked").model_copy(update={"is_active": False}),
    ]
    card_edges = [
        GraphEdge(source=old, target=lost, label="next"),
        GraphEdge(source=lost, target=live, label="next"),
    ]
    merge_leaked_cards(graph, [lost], cards, card_edges)
    by_id = {n.id: n for n in graph.nodes}
    assert [n.id for n in graph.nodes] == [live, lost, old]
    assert by_id[live].status == "active"
    assert by_id[lost].status == "leaked"
    assert by_id[lost].leak == site
    assert not by_id[lost].is_active
    assert by_id[old].status == "leaked"
    assert [(e.source, e.target) for e in graph.edges] == [(lost, live), (old, lost)]


def test_merge_leaked_cards_retags_a_crawled_block_without_a_card() -> None:
    lost = "0x405030"
    graph = GraphSnapshot(nodes=[_node(lost)])
    merge_leaked_cards(graph, [lost], [], [])
    (node,) = graph.nodes
    assert (node.status, node.is_active) == ("leaked", False)


def test_leaked_cards_survive_a_projected_stand_in_mesh() -> None:
    # An index forest replaces an empty live mesh with its cards: leaked ones stay.
    lost, index_card = "0x405030", "index-0"
    graph = GraphSnapshot(nodes=[_node(lost, "leaked")])
    fallback = GraphSnapshot(nodes=[_node(index_card)])
    shown = SnapshotBuilder._with_projection(graph, fallback, LogicalGraphPayload(is_forest=True))
    assert [(n.id, n.status) for n in shown.nodes] == [(index_card, "active"), (lost, "leaked")]
    forest = LogicalGraphPayload(nodes=[_node("vertex-0")], is_forest=True)
    shown = SnapshotBuilder._with_projection(graph, None, forest)
    assert [n.id for n in shown.nodes] == ["vertex-0", lost]


def test_surviving_level_is_the_deepest_frame_both_stops_share() -> None:
    assert _surviving_level(("main",), ("main",)) == 0
    assert _surviving_level(("main",), ("main", "make")) == 0  # stepped into make
    assert _surviving_level(("main", "make"), ("main", "both")) == 0  # make returned, both entered
    assert _surviving_level(("main", "make"), ("main",)) == 0  # returned to main
    assert _surviving_level(("main", "a"), ("main", "a", "b")) == 1
    assert _surviving_level((), ("main",)) == -1  # the first stop


# --------------------------------------------------------------------------- window tail
def test_closing_a_window_hides_roots_for_retention_lines_its_tail_ran() -> None:
    builder, _ = _builder()
    builder.close_window({LINES["p = realloc(p, 16);"]})
    heap = builder.ins.heap
    line = LINES["p = realloc(p, 16);"]
    assert heap.roots_hidden_reason == (
        f"a library may retain memory handed to it on line {line} after the window"
    )
    assert heap.exact  # the journal still sees a realloc the tail ran


def test_closing_a_window_after_a_thread_started_hides_roots() -> None:
    builder, _ = _builder()
    builder.close_window(frozenset(), threads=True)
    assert builder.ins.heap.roots_hidden_reason == "a thread started after the window"


def test_closing_a_window_with_a_quiet_tail_keeps_the_verdicts() -> None:
    builder, _ = _builder()
    builder.close_window(frozenset())
    heap = builder.ins.heap
    assert heap.roots_hidden_reason is None
    assert heap.exact


# --------------------------------------------------------------------------- value origins
SHADOWED = """\
static int pick(int *arr) {
    int pivot = arr[2];
    return pivot;
}
int main(void) {
    int arr[3] = {5, 6, 9};
    return pick(arr);
}
"""


def test_value_origins_read_only_the_leaf_frames_arrays() -> None:
    builder, _ = _builder(code=SHADOWED)
    ctx = StopContext(func="pick", line=3, call_stack=("main", "pick"))
    leaf = ArraySnapshot(name="arr", type="int *", elements=[1, 2, 5], frame_depth=1)
    caller = ArraySnapshot(name="arr", type="int[3]", elements=[5, 6, 9], frame_depth=0)
    frame = ClassifiedFrame(locals={"pivot": 5})

    origins = builder._value_origins(frame, [leaf, caller], ctx)
    assert origins == {"pivot": ValueOrigin(array="arr", index=2)}
    # A caller's array of the same name is never a source of the leaf's locals.
    assert builder._value_origins(frame, [caller], ctx) == {}
