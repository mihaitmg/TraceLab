"""Live leak verdicts from synthetic stops: fake evaluator, frames and crawl results (no gdb)."""

from __future__ import annotations

import sys
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import NoReturn

import pytest

from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.context import StopContext
from tracelab.analysis.scope_filter import ScopeFilter
from tracelab.config import Settings
from tracelab.contracts.snapshot import (
    AllocationSite,
    ArraySnapshot,
    GraphEdge,
    GraphSnapshot,
    LeakSite,
)
from tracelab.dwarf.type_resolver import TypeResolver
from tracelab.gdb.errors import TraceCancelled
from tracelab.gdb.frames import CallerScope, FrameSnapshot, FrameVar
from tracelab.heap import address_space
from tracelab.heap.address_space import AddressLayout
from tracelab.heap.lifecycle import BlockState, HeapBlock
from tracelab.inspect import leak_evidence
from tracelab.inspect.classifier import ClassifiedFrame
from tracelab.inspect.context import StepFrame
from tracelab.inspect.crawl_state import CrawlResult, DecodedBlock
from tracelab.inspect.inferior_layout import DATA_END_EXPR, DATA_START_EXPR, WORD_SIZE_EXPR
from tracelab.inspect.leak_detector import LeakDetector, LeakReport, PreviousStop
from tracelab.inspect.leak_evidence import StopEvidence
from tracelab.inspect.pointer_crawler import PointerCrawler

from .crawl_fakes import inspectors_with_crawler

SOURCE = """\
struct Node { int value; struct Node *next; };
struct Node *make_node(int value) {
    struct Node *node = 0;
    return node;
}
int main(void) {
    struct Node *chain = 0;
    int i = 0;
    i++;
    chain->next = 0;
    chain = 0;
    chain[0].next
        = 0;
    return 0;
}
"""


def line_of(text: str) -> int:
    return next(n for n, line in enumerate(SOURCE.splitlines(), 1) if text in line)


QUIET = line_of("i++;")
WRITE = line_of("chain->next = 0;")
DROP = line_of("chain = 0;")
SPREAD = line_of("chain[0].next")
RETURN = line_of("return node;")
RETURN_MAIN = line_of("return 0;")
DECLARE = line_of("struct Node *node = 0;")
CLOSE = RETURN + 1

PTYPES = {
    "struct Node": "type = struct Node {\n    int value;\n    struct Node *next;\n}",
    "struct Inner": "type = struct Inner {\n    struct Node *p;\n}",
    "struct Wrap": "type = struct Wrap {\n    int n;\n    struct Inner in;\n}",
    "struct Pair": "type = struct Pair {\n    int n;\n    struct Node *head;\n}",
    "Handle": "type = void *",
    "Score": "type = int",
    "struct Rack": "type = struct Rack {\n    int n;\n    Handle slots[2];\n}",
    "struct Tally": "type = struct Tally {\n    int n;\n    Score s[4];\n}",
}
"""``ptype`` cannot resolve ``Opaque``, ``Blob``, ``struct Mystery`` or ``union Lost``."""

WORD = 8
DATA_START, DATA_END = 0x404000, 0x404040
DATA = (DATA_START, DATA_END - DATA_START)
A, B, C, G, TABLE = 0x4052A0, 0x4052C0, 0x4052E0, 0x405300, 0x405400
SIZEOF_NODE = "sizeof(struct Node)"
LAYOUT_ANSWERS = {
    WORD_SIZE_EXPR: str(WORD),
    DATA_START_EXPR: str(DATA_START),
    DATA_END_EXPR: str(DATA_END),
    SIZEOF_NODE: "16",
    "sizeof(struct Rack)": "24",
    "sizeof(struct Tally)": "20",
}
WORKSPACE = Path("/nonexistent")


@pytest.fixture(autouse=True, params=[1 << 47, 1 << 48], ids=["top47", "top48"])
def address_layout(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> AddressLayout:
    """Every test runs under the x86-64 and the arm64 user address-space size."""
    layout = AddressLayout(request.param)
    monkeypatch.setattr(address_space, "host_layout", lambda: layout)
    monkeypatch.setattr(leak_evidence, "host_layout", lambda: layout)
    return layout


def mmap_table() -> int:
    """Where glibc ``mmap``-s a big ``calloc`` (128 KiB or more), next to the libraries."""
    return address_space.host_layout().user_top - 0x8000_0000 + 0x10


def stack_word() -> int:
    return address_space.host_layout().user_top - 0x2000


class FakeEvaluator:
    """Answers expressions from a table and raw reads from a word-addressed memory."""

    def __init__(self, answers: Mapping[str, str]) -> None:
        self.answers = dict(answers)
        self.memory: dict[int, int] = {}
        self.batches: list[list[str]] = []
        self.reads: list[list[tuple[int, int]]] = []
        self.read_error: Exception | None = None

    def evaluate(self, expr: str) -> str | None:
        return self.evaluate_many([expr])[expr]

    def evaluate_many(self, exprs: Iterable[str]) -> dict[str, str | None]:
        ordered = list(exprs)
        self.batches.append(ordered)
        return {e: self.answers.get(e) for e in ordered}

    def evaluate_int(self, expr: str) -> int | None:
        raise AssertionError("the leak detector batches its expressions")

    def read_memory_many(
        self, ranges: Sequence[tuple[int, int]]
    ) -> dict[tuple[int, int], bytes | None]:
        self.reads.append(list(ranges))
        if self.read_error is not None:
            raise self.read_error
        return {
            (start, n): b"".join(
                self.memory.get(start + offset, 0).to_bytes(WORD, sys.byteorder)
                for offset in range(0, n, WORD)
            )
            for start, n in ranges
        }


def ptr(name: str, addr: int | None, level: int = 0, func: str = "main") -> FrameVar:
    value = f"(struct Node *) {hex(addr)}" if addr else "0x0"
    return FrameVar(name, "struct Node *", value, level, func)


class Harness:
    def __init__(self, settings: Settings | None = None) -> None:
        self.evaluator = FakeEvaluator(LAYOUT_ANSWERS)
        self.ptype_calls: list[str] = []
        """Every ``ptype`` the type resolver sent (a GDB console command each)."""
        source = CSourceIndex(SOURCE)
        self.ins = inspectors_with_crawler(
            settings or Settings(workspace_root=WORKSPACE),
            source,
            ScopeFilter(source),
            self.evaluator,
            TypeResolver(self._ptype),
        )
        self.detector = LeakDetector(self.ins)
        self.previous: PreviousStop | None = None

    def _ptype(self, name: str) -> str:
        self.ptype_calls.append(name.strip())
        return PTYPES.get(name.strip(), "")

    def crawl(
        self, roots: Mapping[str, tuple[int, str]], answers: Mapping[str, str]
    ) -> CrawlResult:
        """What the real pointer crawler decodes from ``answers``; its reads are not counted."""
        self.evaluator.answers.update(answers)
        frame = ClassifiedFrame(struct_roots={k: (hex(a), t) for k, (a, t) in roots.items()})
        ctx = StopContext(func="main", line=QUIET, call_stack=("main",))
        result = PointerCrawler(self.ins).crawl(frame, StepFrame(ctx=ctx, step=1))
        self.evaluator.batches.clear()
        return result

    def track(
        self, addr: int, size: int = 16, type_name: str = "struct Node", *, step: int = 1
    ) -> HeapBlock:
        """A tracked block; ``step=0``: allocated before a recording window opened."""
        site = AllocationSite(line=13, function="make_node", size=size, step=step)
        self.ins.heap.record_allocation(hex(addr), size, site)
        return self.ins.heap.ensure(hex(addr), type_name, 0)

    def block(self, addr: int) -> HeapBlock:
        block = self.ins.heap.get(hex(addr))
        assert block is not None
        return block

    def stop(
        self,
        step: int,
        *,
        line: int = QUIET,
        func: str = "main",
        stack: tuple[str, ...] = ("main",),
        variables: Sequence[FrameVar] = (),
        callers: Sequence[CallerScope] = (),
        decoded: Mapping[int, DecodedBlock] | None = None,
        holders: Mapping[int, str] | None = None,
        arrays: Sequence[ArraySnapshot] = (),
        truncated: bool = False,
        crawled: bool = True,
        struct_roots: Mapping[str, tuple[str, str]] | None = None,
        crawl_result: CrawlResult | None = None,
        provisional: Sequence[int] = (),
    ) -> LeakReport:
        frame = FrameSnapshot(call_stack=stack, variables=tuple(variables), callers=tuple(callers))
        ctx = StopContext(func=func, line=line, call_stack=stack)
        crawl = crawl_result or (
            CrawlResult(
                graph=GraphSnapshot(),
                embedded_arrays=[],
                references={},
                decoded={hex(a): d for a, d in (decoded or {}).items()},
                holders={hex(a): h for a, h in (holders or {}).items()},
                truncated=truncated,
            )
            if crawled
            else None
        )
        classified = ClassifiedFrame(struct_roots=dict(struct_roots or {}))
        stop = StopEvidence(
            frame=frame,
            classified=classified,
            arrays=arrays,
            crawl=crawl,
            provisional=tuple(provisional),
        )
        report = self.detector.judge(stop, StepFrame(ctx=ctx, step=step), self.previous)
        self.previous = PreviousStop(frame=frame, ctx=ctx)
        return report


def chain_stop(h: Harness, step: int, *, line: int = QUIET) -> LeakReport:
    """``chain`` holds A, whose words the crawl decoded completely."""
    return h.stop(
        step,
        line=line,
        variables=[ptr("chain", A)],
        decoded={A: DecodedBlock([1], True)},
        holders={A: "chain"},
    )


# ---------------------------------------------------------------------- fast path
def test_no_reads_when_typed_evidence_reaches_every_block() -> None:
    h = Harness()
    h.track(A)

    report = chain_stop(h, 1)

    assert h.evaluator.reads == []
    assert h.evaluator.batches == []  # zero GDB commands of any kind
    assert report.stats.leak_check == "complete"
    assert report.warnings == []
    assert h.block(A).last_reachable_step == 1
    assert h.block(A).holder == "chain"


# ---------------------------------------------------------------------- raw confirmation
def test_global_root_read_once_on_candidate_step() -> None:
    h = Harness()
    h.track(A)
    h.evaluator.memory[DATA_START + 8] = A

    report = h.stop(1)

    assert len(h.evaluator.batches) == 1  # the memoised layout probe
    assert len(h.evaluator.reads) == 1
    assert DATA in h.evaluator.reads[0]
    assert report.warnings == []
    assert report.stats.leak_check == "complete"
    assert h.block(A).state is BlockState.ALLOCATED
    assert h.block(A).last_reachable_step == 1


def test_interior_pointer_from_global_keeps_block() -> None:
    h = Harness()
    h.track(A)
    h.evaluator.memory[DATA_START] = A + 8

    report = h.stop(1)

    assert report.warnings == []
    assert report.stats.leak_check == "complete"
    assert h.block(A).state is BlockState.ALLOCATED


def test_setup_reads_are_lazy_and_batched_once() -> None:
    h = Harness()
    h.track(A)
    h.track(B)
    h.evaluator.memory[DATA_START] = B
    decoded = {A: DecodedBlock([1], True)}

    holds_a = [ptr("chain", A)]
    h.stop(1, variables=holds_a, decoded=decoded)  # B is a candidate until globals are read
    h.stop(2, variables=holds_a, decoded=decoded)

    setup = [WORD_SIZE_EXPR, DATA_START_EXPR, DATA_END_EXPR, SIZEOF_NODE]
    assert h.evaluator.batches == [setup]
    assert len(h.evaluator.reads) == 2


def test_failed_layout_probe_is_inconclusive() -> None:
    h = Harness()
    h.track(A)
    del h.evaluator.answers[DATA_END_EXPR]

    report = h.stop(1)

    assert report.stats.leak_check == "inconclusive"
    assert report.warnings == []
    assert h.evaluator.reads == []
    assert h.block(A).state is BlockState.ALLOCATED


# ---------------------------------------------------------------------- verdicts
def test_leak_reported_once_with_allocation_and_holder() -> None:
    h = Harness()
    h.track(A)
    chain_stop(h, 30, line=DROP)

    report = h.stop(31, line=DROP + 1, variables=[ptr("chain", None)])

    assert len(report.warnings) == 1
    warning = report.warnings[0]
    assert warning.kind == "leak"
    assert warning.line == DROP
    assert warning.function == "main"
    assert warning.expression == "chain"
    assert warning.pointer == "chain"
    assert warning.address == hex(A)
    assert warning.allocation is not None
    assert warning.allocation.line == 13
    assert warning.leak_kind == "definite"
    assert warning.last_reachable_step == 30
    assert report.newly_leaked == [hex(A)]
    assert report.stats.leaked_blocks == 1
    assert report.stats.leak_check == "complete"
    assert h.block(A).state is BlockState.LEAKED

    later = h.stop(32, line=DROP + 1)
    assert later.warnings == []
    assert later.newly_leaked == []


# ---------------------------------------------------------------------- recording windows
def test_a_block_lost_before_the_window_has_no_line_and_no_warning() -> None:
    h = Harness()
    h.track(A, step=0)
    report = h.stop(1, line=20)
    assert report.warnings == []
    assert report.newly_leaked == [hex(A)]
    leak = h.block(A).leak
    assert leak is not None
    assert (leak.step, leak.line, leak.function, leak.holder) == (0, 0, "", "")
    assert report.stats.lost_before_window_blocks == 1
    assert report.stats.lost_before_window_bytes == 16
    assert report.stats.leaked_blocks == 1  # counted in the leaked totals too


def test_a_pre_window_block_proven_reachable_in_the_window_leaks_on_its_line() -> None:
    h = Harness()
    h.track(A, step=0)
    chain_stop(h, 3)
    report = h.stop(4, line=20)
    assert [(w.line, w.address) for w in report.warnings] == [(QUIET, hex(A))]
    assert report.stats.lost_before_window_blocks == 0


def test_provisional_roots_keep_a_block_alive_without_proving_it_reachable() -> None:
    h = Harness()
    h.track(A, step=0)
    inner = ("main", "make")
    report = h.stop(1, func="make", stack=inner, provisional=[A])
    assert report.stats.leak_check == "complete"
    assert report.warnings == []
    assert h.block(A).last_reachable_step is None
    report = h.stop(2)  # main is the leaf again: nothing holds A
    assert report.warnings == []
    assert report.stats.lost_before_window_blocks == 1


def test_a_provisional_root_never_hides_an_in_window_block_at_a_reused_address() -> None:
    h = Harness()
    h.track(A, step=2)  # the pre-window block at A was freed; this one is the window's own
    h.stop(2, func="make", stack=("main", "make"), provisional=[A], variables=[ptr("p", A)])
    report = h.stop(3, line=20, func="make", stack=("main", "make"), provisional=[A])
    assert [(w.line, w.address) for w in report.warnings] == [(QUIET, hex(A))]
    assert report.stats.lost_before_window_blocks == 0


def test_a_provisional_root_stops_covering_a_block_once_a_real_root_proved_it() -> None:
    h = Harness()
    h.track(A, step=0)
    inner = ("main", "make")
    h.stop(
        3,
        func="make",
        stack=inner,
        variables=[ptr("chain", A, func="make")],
        decoded={A: DecodedBlock([1], True)},
        holders={A: "chain"},
        provisional=[A],
    )
    assert h.block(A).last_reachable_step == 3
    report = h.stop(4, line=20, func="make", stack=inner, provisional=[A])
    # Dropped by the line the previous stop showed, as for any block of the window.
    assert [(w.line, w.address) for w in report.warnings] == [(QUIET, hex(A))]
    assert report.stats.lost_before_window_blocks == 0


def test_leak_after_return_is_attributed_to_caller_call_site() -> None:
    h = Harness()
    h.track(A)
    main_at_call = CallerScope(depth=0, func="main", line=41, variables=())
    h.stop(
        40,
        line=RETURN,
        func="make_node",
        stack=("main", "make_node"),
        variables=[ptr("node", A, func="make_node")],
        callers=[main_at_call],
        decoded={A: DecodedBlock([1], True)},
        holders={A: "node"},
    )

    report = h.stop(41, line=42)

    assert len(report.warnings) == 1
    warning = report.warnings[0]
    assert (warning.line, warning.function, warning.expression) == (41, "main", "node")


def test_descending_into_a_call_keeps_the_previous_line() -> None:
    h = Harness()
    h.track(A)
    chain_stop(h, 1, line=DROP)

    report = h.stop(2, line=RETURN, func="make_node", stack=("main", "make_node"))

    assert [(w.line, w.function) for w in report.warnings] == [(DROP, "main")]


def test_definite_and_indirect_kinds() -> None:
    h = Harness()
    h.track(A)
    h.track(B)
    h.stop(
        1,
        line=DROP,
        variables=[ptr("chain", A)],
        decoded={A: DecodedBlock([1, B], True), B: DecodedBlock([2], True)},
        holders={A: "chain", B: "chain->next"},
    )
    h.evaluator.memory.update({A: 1, A + 8: B, B: 2})

    report = h.stop(2, line=DROP + 1)

    found = {(w.address, w.leak_kind, w.expression) for w in report.warnings}
    assert found == {(hex(A), "definite", "chain"), (hex(B), "indirect", "chain->next")}
    assert h.block(B).leak == LeakSite(
        line=DROP, function="main", step=2, kind="indirect", holder="chain->next"
    )


# ---------------------------------------------------------------------- gates
def test_truncated_crawl_pauses_verdict() -> None:
    h = Harness()
    h.track(A)
    chain_stop(h, 1)

    report = h.stop(2, truncated=True)

    assert report.stats.leak_check == "truncated"
    assert report.warnings == []
    assert h.block(A).last_reachable_step == 1
    assert h.evaluator.reads == []
    assert h.stop(3, crawled=False).stats.leak_check == "truncated"


def test_budget_exceeded_is_inconclusive() -> None:
    h = Harness(Settings(workspace_root=WORKSPACE, leak_scan_max_bytes=8))
    h.track(A)

    report = h.stop(1)

    assert h.evaluator.reads == []
    assert report.warnings == []
    assert report.stats.leak_check == "inconclusive"
    assert h.block(A).state is BlockState.ALLOCATED


def test_inexact_ledger_reports_untracked() -> None:
    h = Harness()
    h.track(A)
    h.ins.heap.mark_inexact("over mode stepped over a user call at line 9")

    report = h.stop(1)

    assert report.stats.leak_check == "untracked"
    assert report.warnings == []
    assert h.evaluator.batches == []
    assert h.evaluator.reads == []
    assert h.block(A).state is BlockState.ALLOCATED


def test_hidden_roots_report_inconclusive_and_no_exit_report() -> None:
    """Another thread's stack may hold the only pointer: no verdict, accounting kept."""
    h = Harness()
    h.track(A)
    h.ins.heap.hide_roots("pthread_create() started a thread at line 9")

    report = h.stop(1, line=DROP)

    assert report.stats.leak_check == "inconclusive"
    assert report.warnings == []
    assert report.stats.live_bytes == 16
    assert h.evaluator.batches == []
    assert h.evaluator.reads == []
    assert h.block(A).state is BlockState.ALLOCATED
    assert h.detector.exit_report() is None


def test_hidden_stack_pointer_is_inconclusive() -> None:
    h = Harness()
    h.track(A)
    wrapper = FrameVar("w", "struct Wrap", None, 0, "main")

    report = h.stop(1, variables=[wrapper])

    assert report.stats.leak_check == "inconclusive"
    assert report.warnings == []
    assert h.evaluator.reads == []
    assert h.block(A).state is BlockState.ALLOCATED


# ---------------------------------------------------------------------- E5 cache
def global_holds_opaque_a(h: Harness) -> None:
    """A is reached only through a global and its words were never decoded."""
    h.track(A)
    h.evaluator.memory[DATA_START] = A


def test_raw_cache_reused_until_heap_mutating_line() -> None:
    h = Harness()
    global_holds_opaque_a(h)

    h.stop(1, line=QUIET)
    assert h.evaluator.reads[-1] == [DATA, (A, 16)]
    h.stop(2, line=WRITE)  # the previous line, i++;, writes no heap memory
    assert h.evaluator.reads[-1] == [DATA]
    report = h.stop(3, line=DROP)  # the previous line, chain->next = 0;, does
    assert h.evaluator.reads[-1] == [DATA, (A, 16)]
    assert report.warnings == []


@pytest.mark.parametrize("line", [SPREAD, SPREAD + 1])
def test_raw_cache_dropped_by_either_line_of_a_write_split_in_two(line: int) -> None:
    h = Harness()
    global_holds_opaque_a(h)
    h.stop(1, line=line)
    h.stop(2, line=QUIET)
    assert h.evaluator.reads[-1] == [DATA, (A, 16)]


def test_raw_cache_dropped_when_a_frame_returns_or_the_stack_changes() -> None:
    """Names alone cannot tell a returned leaf from a fresh call of the same function."""
    h = Harness()
    global_holds_opaque_a(h)
    main_at_call = CallerScope(depth=0, func="main", line=QUIET, variables=())
    full, globals_only = [DATA, (A, 16)], [DATA]

    def in_make_node(step: int, line: int) -> None:
        h.stop(
            step,
            line=line,
            func="make_node",
            stack=("main", "make_node"),
            callers=[main_at_call],
        )

    h.stop(1, line=QUIET)
    in_make_node(2, RETURN)
    assert h.evaluator.reads[-1] == full  # the call stack changed
    in_make_node(3, DECLARE)
    assert h.evaluator.reads[-1] == full  # return node; ran: the same names, a new call
    in_make_node(4, CLOSE)
    assert h.evaluator.reads[-1] == globals_only
    in_make_node(5, DECLARE)
    assert h.evaluator.reads[-1] == full  # the leaf's closing brace ran
    h.stop(6, line=QUIET)
    assert h.evaluator.reads[-1] == full  # the leaf returned
    h.stop(7, line=QUIET)
    assert h.evaluator.reads[-1] == globals_only


def test_raw_cache_lists_its_starts() -> None:
    cache = leak_evidence.RawWordCache()
    cache.put(A, [1])
    cache.put(B, [2])
    cache.forget(A)
    assert cache.keys() == (B,)


class _NoScan(dict[str, HeapBlock]):
    def values(self) -> NoReturn:
        raise AssertionError("cache maintenance scanned every block the ledger ever saw")


def test_cache_maintenance_drops_released_entries_without_scanning_the_ledger() -> None:
    """TL-017: the cost follows the cache, not every (purged) block the session saw."""
    h = Harness()
    for addr in (A, B, C, G):
        h.track(addr)
        h.detector._cache.put(addr, [addr])
    h.detector._cache.put(TABLE, [TABLE])  # no ledger block holds it any more
    h.ins.heap.mark_freed(hex(B), 2, freed_by="b")
    h.ins.heap.mark_leaked(hex(C), LeakSite(line=DROP, function="main", step=2, kind="definite"))
    h.ins.heap.mark_freed(hex(G), 2, freed_by="g")
    assert h.ins.heap.purge_unreferenced(3, {}) == [hex(B), hex(G)]
    h.ins.heap.mark_freed(hex(B), 3, freed_by="b")  # a purged address freed again
    h.ins.heap._blocks = _NoScan(h.ins.heap._blocks)

    ctx = StopContext(func="main", line=QUIET, call_stack=("main",))
    h.detector._maintain_cache(
        StepFrame(ctx=ctx, step=4), PreviousStop(FrameSnapshot(("main",), ()), ctx)
    )

    assert h.detector._cache.keys() == (A,)


def test_unjudged_window_sets_last_reachable_step() -> None:
    h = Harness()
    h.track(A)
    chain_stop(h, 30)
    h.stop(31, truncated=True)

    report = h.stop(32)

    assert [w.last_reachable_step for w in report.warnings] == [30]


def test_failed_pass_reports_inconclusive() -> None:
    h = Harness()
    h.track(A)
    h.evaluator.read_error = RuntimeError("pipe closed")

    report = h.stop(1)

    assert report.stats.leak_check == "inconclusive"
    assert report.warnings == []
    assert h.block(A).state is BlockState.ALLOCATED
    assert h.block(A).last_reachable_step is None

    h.evaluator.read_error = TraceCancelled("cancelled")
    with pytest.raises(TraceCancelled):
        h.stop(2)


# ---------------------------------------------------------------------- evidence sources
def test_words_of_untracked_containers_and_arrays_are_roots() -> None:
    h = Harness()
    h.track(A)
    h.track(B)
    h.ins.heap.ensure(hex(G), "struct Node", 0)  # drawn, size unknown: untracked
    arrays = [ArraySnapshot(name="slots", type="struct Node *[2]", elements=["0x0", hex(B)])]

    report = h.stop(
        1,
        variables=[ptr("g", G)],
        decoded={G: DecodedBlock([3, A], True)},
        holders={G: "g", A: "g->next"},
        arrays=arrays,
    )

    assert report.stats.leak_check == "complete"
    assert h.evaluator.batches == []
    assert h.block(A).holder == "g->next"
    assert h.block(B).holder == "slots[1]"


@pytest.mark.parametrize("owner_tracked", [False, True])
def test_block_held_only_through_untracked_heap_table_is_inconclusive(owner_tracked: bool) -> None:
    """``g->heads`` is an untracked table of unknown length; its only slot holds A."""
    h = Harness()
    h.track(A)
    if owner_tracked:
        h.track(G)
    else:
        h.ins.heap.ensure(hex(G), "struct Node", 0)
    h.evaluator.memory.update({G: 2, G + 8: TABLE, TABLE: A})

    report = h.stop(
        1,
        variables=[ptr("g", G)],
        decoded={G: DecodedBlock([2, TABLE], False)},
        holders={G: "g"},
    )

    assert report.stats.leak_check == "inconclusive"
    assert report.warnings == []
    assert h.block(A).state is BlockState.ALLOCATED
    assert h.block(A).last_reachable_step is None


def test_untracked_block_reached_without_decoded_words_is_inconclusive() -> None:
    """A global holds an untracked block the crawl never visited: its words are unknown."""
    h = Harness()
    h.track(A)
    h.ins.heap.ensure(hex(G), "struct Node", 0)
    h.evaluator.memory.update({DATA_START: G, G + 8: A})

    report = h.stop(1)

    assert report.stats.leak_check == "inconclusive"
    assert report.warnings == []
    assert h.block(A).state is BlockState.ALLOCATED


def test_untracked_table_held_by_a_global_is_inconclusive() -> None:
    h = Harness()
    h.track(A)
    h.evaluator.memory.update({DATA_START: TABLE, TABLE: A})

    report = h.stop(1)

    assert report.stats.leak_check == "inconclusive"
    assert report.warnings == []


def test_a_primitive_pointer_into_undecoded_heap_does_not_block_a_leak() -> None:
    """A ``char *`` target holds no pointer by its type, so the leak of A stands."""
    h = Harness()
    h.track(A)
    text = FrameVar("name", "char *", f'{hex(TABLE)} "abc"', 0, "main")

    report = h.stop(1, variables=[text])

    assert report.stats.leak_check == "complete"
    assert [w.address for w in report.warnings] == [hex(A)]


@pytest.mark.parametrize("zone", ["brk", "mmap"])
def test_untracked_table_of_any_size_held_by_a_local_is_inconclusive(zone: str) -> None:
    table = TABLE if zone == "brk" else mmap_table()
    h = Harness()
    h.track(A)
    h.evaluator.memory[table] = A

    report = h.stop(1, variables=[FrameVar("table", "struct Node **", hex(table), 0, "main")])

    assert report.stats.leak_check == "inconclusive"
    assert report.warnings == []


def test_mmap_table_held_by_a_global_is_inconclusive_and_has_no_exit_report() -> None:
    h = Harness()
    h.track(A)
    h.evaluator.memory.update({DATA_START: mmap_table(), mmap_table(): A})

    report = h.stop(1)

    assert report.stats.leak_check == "inconclusive"
    assert report.warnings == []
    assert h.detector.exit_report() is None


def test_struct_field_pointing_at_an_mmap_table_is_inconclusive() -> None:
    """The crawl marks a struct incomplete when a field points past the heap window."""
    h = Harness()
    h.track(A)
    h.track(G)
    h.evaluator.memory.update({G: 2, G + 8: mmap_table(), mmap_table(): A})

    report = h.stop(
        1,
        variables=[ptr("g", G)],
        decoded={G: DecodedBlock([2, mmap_table()], False)},
        holders={G: "g"},
    )

    assert report.stats.leak_check == "inconclusive"
    assert report.warnings == []


def test_pointer_to_an_unresolvable_struct_into_undecoded_memory_is_inconclusive() -> None:
    h = Harness()
    h.track(A)
    opaque = FrameVar("handle", "struct Opaque *", hex(TABLE), 0, "main")

    report = h.stop(1, variables=[opaque])

    assert report.stats.leak_check == "inconclusive"


def test_text_in_a_tracked_buffer_is_no_pointer() -> None:
    """``"walk"`` read as a word lies between the brk heap and the mmap window."""
    h = Harness()
    h.track(A, type_name="")  # char *text = malloc(16); strcpy(text, "walk");
    h.track(B)
    h.evaluator.memory[A] = int.from_bytes(b"walk\0\0\0\0", sys.byteorder)
    text = FrameVar("text", "char *", f'{hex(A)} "walk"', 0, "main")

    report = h.stop(1, variables=[text])

    assert report.stats.leak_check == "complete"
    assert [(w.address, w.leak_kind) for w in report.warnings] == [(hex(B), "definite")]


@pytest.mark.parametrize(
    ("offset", "check"), [(-16, "inconclusive"), (0, "complete")], ids=["inside", "past"]
)
def test_brk_zone_ends_at_the_address_space_limit(offset: int, check: str) -> None:
    """The inferior's RLIMIT_AS caps the brk heap above ``.bss`` (randomisation off)."""
    h = Harness()
    h.track(A)
    h.evaluator.memory[DATA_START] = DATA_END + Settings().inferior_address_space_bytes + offset

    assert h.stop(1).stats.leak_check == check


@pytest.mark.parametrize("zone", ["brk", "mmap"])
def test_complete_owner_aiming_at_an_untracked_table_is_inconclusive(zone: str) -> None:
    """A ``void *payload`` field decodes completely, yet its target was never read."""
    table = TABLE if zone == "brk" else mmap_table()
    h = Harness()
    h.track(A)
    h.track(G)
    h.evaluator.memory.update({G: 2, G + 8: table, table: A})

    report = h.stop(
        1,
        variables=[ptr("g", G)],
        decoded={G: DecodedBlock([2, table], True, pointers=[table])},
        holders={G: "g"},
    )

    assert report.stats.leak_check == "inconclusive"
    assert report.warnings == []


def test_owner_aiming_at_a_decoded_untracked_struct_still_judges() -> None:
    """The target was decoded completely, so the verdict on B depends on nothing unread."""
    h = Harness()
    h.track(A)
    h.track(B)
    h.track(G)
    h.ins.heap.ensure(hex(TABLE), "struct Node", 0)  # drawn, size unknown: untracked

    report = h.stop(
        1,
        variables=[ptr("g", G)],
        decoded={
            G: DecodedBlock([2, TABLE], True, pointers=[TABLE]),
            TABLE: DecodedBlock([7, A], True),
        },
        holders={G: "g", TABLE: "g->next", A: "g->next->next"},
    )

    assert report.stats.leak_check == "complete"
    assert [(w.address, w.leak_kind) for w in report.warnings] == [(hex(B), "definite")]


@pytest.mark.parametrize("decl", ["Handle", "Opaque"])
def test_typedef_or_unresolvable_local_holding_an_untracked_table_is_inconclusive(
    decl: str,
) -> None:
    """``Handle h = table;`` (``typedef void *Handle;``): the spelling has no ``*``."""
    h = Harness()
    h.track(A)
    h.evaluator.memory[TABLE] = A

    report = h.stop(1, variables=[FrameVar("h", decl, hex(TABLE), 0, "main")])

    assert report.stats.leak_check == "inconclusive"
    assert report.warnings == []


def gen_owner(h: Harness, struct: str, size: int, body: str) -> CrawlResult:
    """``g`` holds the tracked ``struct`` at G, decoded by the real crawler from ``body``."""
    h.track(G, size=size, type_name=struct)
    crawl = h.crawl({"g": (G, struct)}, {f"*(({struct} *){hex(G)})": body})
    assert crawl.decoded[hex(G)].complete is True  # no gate other than the aimed slots
    return crawl


def test_crawled_typedef_pointer_slots_aiming_at_an_untracked_table_are_inconclusive() -> None:
    """``Handle slots[2]`` aims at a table nobody decoded; the table holds A."""
    h = Harness()
    h.track(A)
    h.evaluator.memory[TABLE] = A
    crawl = gen_owner(h, "struct Rack", 24, f"{{n = 1, slots = {{{hex(TABLE)}, 0x0}}}}")

    report = h.stop(
        1, variables=[FrameVar("g", "struct Rack *", hex(G), 0, "main")], crawl_result=crawl
    )

    assert report.stats.leak_check == "inconclusive"
    assert report.warnings == []
    assert h.block(A).state is BlockState.ALLOCATED


def test_crawled_int_typedef_array_holds_no_pointer() -> None:
    """``Score s[4]`` (``typedef int Score;``): an integer that looks like a heap address
    is no pointer, so the lost block A is still judged."""
    h = Harness()
    h.track(A)
    crawl = gen_owner(h, "struct Tally", 20, f"{{n = 4, s = {{{TABLE}, 2, 3, 4}}}}")

    report = h.stop(
        1, variables=[FrameVar("g", "struct Tally *", hex(G), 0, "main")], crawl_result=crawl
    )

    assert report.stats.leak_check == "complete"
    assert [(w.address, w.leak_kind) for w in report.warnings] == [(hex(A), "definite")]


def test_typed_roots_resolve_no_type_on_a_healthy_step() -> None:
    """Typedef and unresolvable spellings cost no ``ptype`` while every block is reached,
    and at most one per spelling per session once a step is a candidate."""
    h = Harness()
    h.track(A)
    image = "0x401136"  # an address in the executable image: never a container
    typed = [FrameVar("h", "Handle", image, 0, "main"), FrameVar("o", "Opaque", image, 0, "main")]

    healthy = h.stop(
        1,
        variables=[ptr("chain", A), *typed],
        decoded={A: DecodedBlock([1], True)},
        holders={A: "chain"},
    )
    assert healthy.stats.leak_check == "complete"
    assert h.evaluator.batches == []
    assert h.ptype_calls == []

    dropped = h.stop(2, variables=typed)  # ``chain`` dropped: a candidate step
    assert dropped.stats.leak_check == "complete"
    assert [w.address for w in dropped.warnings] == [hex(A)]
    h.track(B)
    h.stop(3, variables=typed)  # another candidate step, B lost
    assert h.ptype_calls.count("Handle") == 1
    assert h.ptype_calls.count("Opaque") == 1


def test_stack_and_image_words_are_no_containers() -> None:
    """Pointers into the stack, the executable image or the data region hide nothing."""
    h = Harness()
    h.track(A)
    stack_slot = stack_word()
    h.evaluator.memory.update({DATA_START: stack_slot, DATA_START + 8: 0x401136})
    walker = FrameVar("cursor", "struct Node **", hex(DATA_START + 16), 0, "main")

    report = h.stop(1, variables=[walker])

    assert report.stats.leak_check == "complete"
    assert [w.address for w in report.warnings] == [hex(A)]


def test_stack_array_cut_by_the_array_cap_is_inconclusive() -> None:
    h = Harness()
    h.track(A)
    pool = ArraySnapshot(name="pool", type="struct Node *", elements=["0x0"] * 256, capacity=256)

    report = h.stop(
        1, variables=[FrameVar("pool", "struct Node *[300]", None, 0, "main")], arrays=[pool]
    )

    assert report.stats.leak_check == "inconclusive"
    assert report.warnings == []


def test_stack_array_without_a_snapshot_is_inconclusive() -> None:
    h = Harness()
    h.track(A)

    report = h.stop(1, variables=[FrameVar("pool", "struct Node *[4]", None, 0, "main")])

    assert report.stats.leak_check == "inconclusive"


def test_fully_listed_stack_array_is_evidence() -> None:
    h = Harness()
    h.track(A)
    pool = ArraySnapshot(name="pool", type="struct Node *", elements=["0x0", hex(A)], capacity=2)

    report = h.stop(
        1, variables=[FrameVar("pool", "struct Node *[2]", None, 0, "main")], arrays=[pool]
    )

    assert report.stats.leak_check == "complete"
    assert h.evaluator.batches == []
    assert h.block(A).holder == "pool[1]"


@pytest.mark.parametrize(
    "local",
    [
        FrameVar("pairs", "struct Pair [2]", None, 0, "main"),  # arrays list scalar fields only
        FrameVar("pair", "struct Pair", None, 0, "main"),  # a struct value the crawl skipped
        FrameVar("lost", "struct Mystery", None, 0, "main"),  # a type ptype cannot resolve
        FrameVar("u", "union Lost", None, 0, "main"),
        FrameVar("blob", "Blob", None, 0, "main"),  # a typedef ptype cannot resolve
        FrameVar("blobs", "Blob [2]", None, 0, "main"),
    ],
    ids=[
        "struct-array",
        "uncrawled-struct",
        "unresolved-type",
        "unresolved-union",
        "unresolved-typedef",
        "unresolved-typedef-array",
    ],
)
def test_aggregate_hiding_pointers_is_inconclusive(local: FrameVar) -> None:
    h = Harness()
    h.track(A)

    report = h.stop(1, variables=[local])

    assert report.stats.leak_check == "inconclusive"
    assert report.warnings == []


def test_caller_struct_value_is_inconclusive_but_a_crawled_leaf_struct_is_evidence() -> None:
    h = Harness()
    h.track(A)
    pair = FrameVar("pair", "struct Pair", None, 0, "main")
    stack_addr = stack_word()
    leaf = h.stop(
        1,
        variables=[pair],
        struct_roots={"pair": (hex(stack_addr), "struct Pair")},
        decoded={stack_addr: DecodedBlock([1, A], True)},
        holders={stack_addr: "pair", A: "pair->head"},
    )
    assert leaf.stats.leak_check == "complete"
    assert h.block(A).holder == "pair->head"

    in_callee = h.stop(
        2,
        line=RETURN,
        func="make_node",
        stack=("main", "make_node"),
        callers=[CallerScope(depth=0, func="main", line=QUIET, variables=(pair,))],
        decoded={A: DecodedBlock([1], True)},
    )
    assert in_callee.stats.leak_check == "inconclusive"
    assert in_callee.warnings == []


# ---------------------------------------------------------------------- exit report
def test_exit_report_splits_still_reachable_possibly_lost_lost() -> None:
    h = Harness()
    h.track(A)
    h.track(B, size=64)
    h.track(C)
    h.evaluator.memory.update({DATA_START: A, DATA_START + 8: B + 8})

    report = h.detector.exit_report()

    assert report is not None
    assert (report.still_reachable_bytes, report.still_reachable_blocks) == (16, 1)
    assert (report.possibly_lost_bytes, report.possibly_lost_blocks) == (64, 1)
    assert (report.lost_bytes, report.lost_blocks) == (16, 1)
    assert {(b.address, b.size, b.state) for b in report.blocks} == {
        (hex(A), 16, "still_reachable"),
        (hex(B), 64, "possibly_lost"),
        (hex(C), 16, "lost"),
    }
    assert len(h.evaluator.reads) == 1


def test_exit_report_follows_completely_decoded_untracked_blocks() -> None:
    """global -> untracked G (decoded [3, A]) -> tracked A: A is still reachable."""
    h = Harness()
    h.track(A)
    h.ins.heap.ensure(hex(G), "struct Node", 0)
    h.evaluator.memory.update({DATA_START: G, G + 8: A})
    step = h.stop(1, decoded={G: DecodedBlock([3, A], True)}, holders={G: "g_head"})
    assert step.stats.leak_check == "complete"

    report = h.detector.exit_report()

    assert report is not None
    assert [(b.address, b.state) for b in report.blocks] == [(hex(A), "still_reachable")]


def _linked_after_the_last_stop(*stops: dict[str, object]) -> Harness:
    """Global -> A, and ``A->next = B`` written once the trace has shown its last stop."""
    h = Harness()
    h.track(A)
    h.track(B)
    h.evaluator.memory[DATA_START] = A
    for step, options in enumerate(stops, start=1):
        shown: dict[str, object] = {
            "variables": [ptr("chain", A), ptr("node", B)],
            "decoded": {A: DecodedBlock([1], True), B: DecodedBlock([2], True)},
        }
        assert h.stop(step, **(shown | options)).stats.leak_check in {"complete", "truncated"}  # type: ignore[arg-type]
    h.evaluator.reads.clear()
    h.evaluator.memory[A + 8] = B
    return h


@pytest.mark.parametrize(
    "stops",
    [
        [{"line": WRITE}],
        [{"func": "make_node", "stack": ("main", "make_node"), "line": RETURN}],
        [{"line": QUIET}, {"line": RETURN_MAIN, "crawled": False}],
    ],
    ids=["writing-line", "below-main", "no-crawl"],
)
def test_exit_report_reads_afresh_what_ran_after_the_last_stop(
    stops: list[dict[str, object]],
) -> None:
    h = _linked_after_the_last_stop(*stops)
    report = h.detector.exit_report()
    assert report is not None
    assert (report.still_reachable_blocks, report.lost_blocks) == (2, 0)


def test_exit_report_reuses_the_last_stop_when_its_line_writes_nothing() -> None:
    h = _linked_after_the_last_stop({"line": RETURN_MAIN})
    h.detector.exit_report()
    assert h.evaluator.reads == [[DATA]]  # both blocks were decoded in full


@pytest.mark.parametrize("decoded", [None, DecodedBlock([3], False)], ids=["absent", "partial"])
def test_exit_report_is_none_when_an_untracked_block_hides_words(
    decoded: DecodedBlock | None,
) -> None:
    h = Harness()
    h.track(A)
    h.ins.heap.ensure(hex(G), "struct Node", 0)
    h.evaluator.memory.update({DATA_START: G, G + 8: A})
    h.stop(1, variables=[ptr("a", A)], decoded={G: decoded} if decoded else {})

    assert h.detector.exit_report() is None


def test_exit_report_is_none_when_a_global_holds_an_untracked_table() -> None:
    h = Harness()
    h.track(A)
    h.evaluator.memory.update({DATA_START: TABLE, TABLE: A})

    assert h.detector.exit_report() is None


def test_exit_report_counts_leaked_blocks_lost_and_needs_an_exact_ledger() -> None:
    h = Harness()
    h.track(A)
    chain_stop(h, 1, line=DROP)
    h.stop(2, line=DROP + 1)

    report = h.detector.exit_report()
    assert report is not None
    assert (report.lost_bytes, report.lost_blocks) == (16, 1)

    h.ins.heap.mark_inexact("free() argument not evaluated: p")
    assert h.detector.exit_report() is None


def test_pinned_block_is_never_leaked_and_is_still_reachable_at_exit() -> None:
    """``putenv(p); p = NULL;``: libc keeps A, and A keeps B through its words."""
    h = Harness()
    h.track(A)
    h.track(B)
    h.ins.heap.pin(hex(A), "putenv() may keep it")
    assert h.block(A).pinned == "putenv() may keep it"
    assert h.block(B).pinned is None
    decoded = {A: DecodedBlock([1, B], True), B: DecodedBlock([2], True)}

    report = h.stop(1, line=DROP, decoded=decoded)
    assert report.stats.leak_check == "complete"
    assert report.warnings == []
    assert h.evaluator.reads == []  # pinned roots decide on the fast path

    exit_report = h.detector.exit_report()
    assert exit_report is not None
    assert (exit_report.still_reachable_blocks, exit_report.lost_blocks) == (2, 0)


def test_pin_ignores_untracked_and_released_addresses() -> None:
    h = Harness()
    h.track(A)
    h.ins.heap.mark_freed(hex(A), 1, freed_by="p", via="free")
    h.ins.heap.pin(hex(A), "late")
    h.ins.heap.pin(hex(C), "unknown")
    assert h.block(A).pinned is None
    assert h.ins.heap.get(hex(C)) is None


# ---------------------------------------------------------------------- leaked cards
def test_leaked_graph_caps_and_replays_fields() -> None:
    h = Harness()
    addrs = [0x406000 + 0x20 * n for n in range(10)]
    for n, addr in enumerate(addrs):
        block = h.track(addr)
        block.fields = {"value": n, "next": hex(addrs[n + 1]) if n < 9 else "NULL"}
        if n < 9:
            block.edges = [GraphEdge(source=hex(addr), target=hex(addrs[n + 1]), label="next")]
        h.ins.heap.mark_leaked(
            hex(addr), LeakSite(line=DROP, function="main", step=n + 1, kind="definite")
        )
    h.track(0x407000, type_name="")  # an untyped leaked block is never drawn
    newest = LeakSite(line=DROP, function="main", step=99, kind="definite")
    h.ins.heap.mark_leaked(hex(0x407000), newest)

    nodes, edges = h.detector.leaked_graph()

    assert [n.id for n in nodes] == [hex(a) for a in reversed(addrs[2:])]
    assert all(n.status == "leaked" for n in nodes)
    assert all(n.fields["value"] == addrs.index(int(n.id, 16)) for n in nodes)
    assert all(n.leak is not None and n.allocation is not None for n in nodes)
    assert len(edges) == 7  # edges among the eight drawn cards only
    assert {e.source for e in edges} <= {n.id for n in nodes}
    assert {e.target for e in edges} <= {n.id for n in nodes}
