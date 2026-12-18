"""Replaying allocator journal batches into the heap ledger."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from pathlib import Path

from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.scope_filter import ScopeFilter
from tracelab.config import Settings
from tracelab.contracts.snapshot import AllocationSite
from tracelab.dwarf.type_resolver import TypeResolver
from tracelab.gdb.frames import FrameSnapshot
from tracelab.heap.journal import EventKind, JournalBatch, JournalEvent, LostFlag
from tracelab.inspect.allocation_journal import AllocationJournal
from tracelab.inspect.context import Inspectors

from .crawl_fakes import inspectors_with_crawler

SOURCE = """\
#include <stdlib.h>
int main(void) {
    char *a = malloc(8);
    char *b = malloc(16);
    free(a); free(b);
    a = realloc(a, 32);
    return 0;
}
"""
MALLOC_LINE, FREE_LINE = 3, 5
CALLER = {0x401100: 3, 0x401200: 4, 0x401300: 5, 0x401400: 6}
A, B = 0x4052A0, 0x4052C0
STACK = ("main",)
NO_LOSS = LostFlag(0)


class FakeJournal:
    def __init__(self, *batches: JournalBatch) -> None:
        self.batches = list(batches)

    def read_new(self) -> JournalBatch:
        if not self.batches:
            return batch()
        return self.batches.pop(0)


class NoGdb:
    def __init__(self) -> None:
        self.sent: list[str] = []

    def evaluate(self, expr: str) -> str | None:
        self.sent.append(expr)
        return None

    def evaluate_many(self, exprs: Iterable[str]) -> dict[str, str | None]:
        exprs = list(exprs)
        self.sent.extend(exprs)
        return dict.fromkeys(exprs)

    def evaluate_int(self, expr: str) -> int | None:
        self.sent.append(expr)
        return None

    def read_memory_many(
        self, ranges: Sequence[tuple[int, int]]
    ) -> dict[tuple[int, int], bytes | None]:
        return dict.fromkeys(ranges)


def event(
    kind: EventKind,
    *,
    result: int = 0,
    arg: int = 0,
    size: int = 0,
    caller: int = 0x401100,
    failed: bool = False,
) -> JournalEvent:
    return JournalEvent(kind=kind, failed=failed, result=result, arg=arg, size=size, caller=caller)


def batch(
    *events: JournalEvent,
    attached: bool = True,
    lost: LostFlag = NO_LOSS,
    corrupt: str | None = None,
    in_flight: bool = False,
    stalled: bool = False,
    tcache_key: int | None = None,
) -> JournalBatch:
    return JournalBatch(
        events=events,
        attached=attached,
        lost=lost,
        corrupt=corrupt,
        in_flight=in_flight,
        stalled=stalled,
        tcache_key=tcache_key,
    )


def make(*batches: JournalBatch, journal: bool = True) -> tuple[Inspectors, AllocationJournal]:
    source = CSourceIndex(SOURCE)
    gdb = NoGdb()
    ins = inspectors_with_crawler(
        Settings(workspace_root=Path("/nonexistent")),
        source,
        ScopeFilter(source),
        gdb,
        TypeResolver(lambda _name: ""),
        journal=FakeJournal(*batches) if journal else None,
        lines=CALLER.get,
    )
    return ins, AllocationJournal(ins)


def frame(stack: tuple[str, ...] = STACK) -> FrameSnapshot:
    return FrameSnapshot(call_stack=stack, variables=(), callers=())


def _stats(ins: Inspectors) -> tuple[int, int, int, int]:
    s = ins.heap.stats("complete")
    return s.total_allocs, s.total_frees, s.live_blocks, s.live_bytes


def test_malloc_event_records_tracked_block_with_call_site_line() -> None:
    ins, journal = make(batch(event(EventKind.MALLOC, result=A, size=8, caller=0x401100)))
    journal.apply(frame(), step=2, prev_line=MALLOC_LINE)
    block = ins.heap.get(hex(A))
    assert block is not None
    assert block.allocation == AllocationSite(line=3, function="main", size=8, step=2)
    assert ins.heap.proven_size(hex(A)) == 8
    assert ins.heap.exact
    assert ins.evaluator.sent == []  # type: ignore[attr-defined]


def test_allocation_outside_the_line_table_has_an_unknown_site() -> None:
    ins, journal = make(batch(event(EventKind.STRDUP, result=A, size=4, caller=0x7F0000001234)))
    journal.apply(frame(), step=2, prev_line=MALLOC_LINE)
    block = ins.heap.get(hex(A))
    assert block is not None
    assert block.allocation == AllocationSite(line=0, function="", size=4, step=2)


def test_free_event_releases_with_via_free_and_paired_name() -> None:
    ins, journal = make(
        batch(event(EventKind.MALLOC, result=A, size=8)),
        batch(event(EventKind.FREE, arg=A, caller=0x401300)),
    )
    journal.apply(frame(), step=1, prev_line=None)
    journal.apply(frame(), step=2, prev_line=6)  # "a = realloc(a, 32);" has no free()
    block = ins.heap.get(hex(A))
    assert block is not None
    assert block.is_released
    assert block.freed_via == "free"
    assert block.freed_by_expr is None
    assert block.freed_at_step == 2


def test_two_frees_on_one_line_pair_names_in_order() -> None:
    ins, journal = make(
        batch(
            event(EventKind.MALLOC, result=A, size=8), event(EventKind.MALLOC, result=B, size=16)
        ),
        batch(event(EventKind.FREE, arg=A), event(EventKind.FREE, arg=B)),
    )
    journal.apply(frame(), step=1, prev_line=None)
    journal.apply(frame(), step=2, prev_line=FREE_LINE)
    first, second = ins.heap.get(hex(A)), ins.heap.get(hex(B))
    assert first is not None
    assert second is not None
    assert (first.freed_by_expr, second.freed_by_expr) == ("a", "b")
    assert _stats(ins) == (2, 2, 0, 0)


def test_free_names_are_not_paired_across_a_call_boundary() -> None:
    ins, journal = make(
        batch(
            event(EventKind.MALLOC, result=A, size=8), event(EventKind.MALLOC, result=B, size=16)
        ),
        batch(event(EventKind.FREE, arg=A), event(EventKind.FREE, arg=B)),
    )
    journal.apply(frame(), step=1, prev_line=None)
    journal.apply(frame(("main", "drop")), step=2, prev_line=FREE_LINE)
    block = ins.heap.get(hex(A))
    assert block is not None
    assert block.freed_by_expr is None
    assert block.freed_via == "free"


def test_realloc_in_place_counts_free_plus_alloc() -> None:
    ins, journal = make(
        batch(event(EventKind.MALLOC, result=A, size=8)),
        batch(event(EventKind.REALLOC, result=A, arg=A, size=32, caller=0x401400)),
    )
    journal.apply(frame(), step=1, prev_line=None)
    journal.apply(frame(), step=2, prev_line=6)
    assert ins.heap.proven_size(hex(A)) == 32
    assert not ins.heap.is_released(hex(A))
    assert _stats(ins) == (2, 1, 1, 32)
    assert ins.heap.exact


def test_realloc_move_releases_old_block() -> None:
    ins, journal = make(
        batch(event(EventKind.MALLOC, result=A, size=8)),
        batch(event(EventKind.REALLOC, result=B, arg=A, size=32)),
    )
    journal.apply(frame(), step=1, prev_line=None)
    journal.apply(frame(), step=2, prev_line=6)
    old = ins.heap.get(hex(A))
    assert old is not None
    assert old.is_released
    assert old.freed_via == "realloc"
    assert ins.heap.proven_size(hex(B)) == 32
    assert _stats(ins) == (2, 1, 1, 32)


def test_realloc_zero_frees_and_failed_realloc_keeps_block() -> None:
    ins, journal = make(
        batch(event(EventKind.MALLOC, result=A, size=8), event(EventKind.MALLOC, result=B, size=8)),
        batch(
            event(EventKind.REALLOC, result=0, arg=A, size=0),
            event(EventKind.REALLOC, result=0, arg=B, size=1 << 40, failed=True),
        ),
    )
    journal.apply(frame(), step=1, prev_line=None)
    journal.apply(frame(), step=2, prev_line=6)
    assert ins.heap.is_released(hex(A))
    assert ins.heap.proven_size(hex(B)) == 8
    assert _stats(ins) == (2, 1, 1, 8)
    assert ins.heap.exact


def test_getdelim_growth_is_realloc() -> None:
    ins, journal = make(
        batch(event(EventKind.GETDELIM, result=A, arg=0, size=120)),
        batch(event(EventKind.GETDELIM, result=B, arg=A, size=240)),
    )
    journal.apply(frame(), step=1, prev_line=None)
    journal.apply(frame(), step=2, prev_line=None)
    old = ins.heap.get(hex(A))
    assert old is not None
    assert old.freed_via == "realloc"
    assert ins.heap.proven_size(hex(B)) == 240
    assert _stats(ins) == (2, 1, 1, 240)


def test_zero_size_malloc_is_one_tracked_block_of_zero_bytes() -> None:
    ins, journal = make(batch(event(EventKind.MALLOC, result=A, size=0)))
    journal.apply(frame(), step=1, prev_line=None)
    assert ins.heap.proven_size(hex(A)) == 0
    assert _stats(ins) == (1, 0, 1, 0)
    assert ins.heap.stats("complete").untracked_blocks == 0


def test_failed_allocation_changes_nothing() -> None:
    ins, journal = make(batch(event(EventKind.MALLOC, result=0, size=1 << 40, failed=True)))
    journal.apply(frame(), step=1, prev_line=None)
    assert ins.heap.blocks() == []
    assert ins.heap.exact


def test_free_of_untracked_address_changes_no_counter() -> None:
    ins, journal = make(batch(event(EventKind.FREE, arg=A), event(EventKind.FREE, arg=0)))
    journal.apply(frame(), step=1, prev_line=None)
    assert _stats(ins) == (0, 0, 0, 0)
    assert ins.heap.exact


def test_lost_or_unattached_or_corrupt_marks_inexact() -> None:
    for spoiled, reason in (
        (batch(lost=LostFlag.OVERFLOW), "overflow"),
        (batch(lost=LostFlag.REENTRANT | LostFlag.BEFORE_ATTACH), "reentrant"),
        (batch(attached=False), "not attached"),
        (batch(corrupt="bad magic"), "bad magic"),
    ):
        ins, journal = make(spoiled)
        journal.apply(frame(), step=1, prev_line=None)
        assert not ins.heap.exact
        assert reason in (ins.heap.inexact_reason or "")


def test_overflowed_journal_turns_leak_checks_off() -> None:
    ins, journal = make(batch(event(EventKind.MALLOC, result=A, size=8), lost=LostFlag.OVERFLOW))
    journal.apply(frame(), step=1, prev_line=None)
    assert ins.heap.stats("complete").live_blocks == 1
    assert not ins.heap.exact  # the leak detector reports "untracked" from here on


def test_missing_journal_marks_inexact_once() -> None:
    ins, journal = make(journal=False)
    journal.apply(frame(), step=1, prev_line=None)
    assert ins.heap.inexact_reason == "allocation journal unavailable"
    journal.apply(frame(), step=2, prev_line=None)
    assert ins.heap.inexact_reason == "allocation journal unavailable"


def test_in_flight_call_is_exposed_for_this_stop_only() -> None:
    ins, journal = make(batch(in_flight=True), batch())
    journal.apply(frame(), step=1, prev_line=None)
    assert ins.heap.lagging
    assert ins.heap.exact
    journal.apply(frame(), step=2, prev_line=None)
    assert not ins.heap.lagging


def test_drain_at_exit_marks_uncommitted_records_inexact() -> None:
    ins, journal = make(batch(event(EventKind.FREE, arg=A), stalled=True))
    journal.drain(step=9)
    assert not ins.heap.exact
    assert "uncommitted" in (ins.heap.inexact_reason or "")


RETURN_SOURCE = """\
#include <stdlib.h>
static char *make(void) {
    return malloc(8);
}
int main(void) {
    char *p = make();
    free(p);
    return 0;
}
"""


def test_block_allocated_by_a_return_line_is_in_flight_at_the_closing_brace() -> None:
    source = CSourceIndex(RETURN_SOURCE)
    ins = inspectors_with_crawler(
        Settings(workspace_root=Path("/nonexistent")),
        source,
        ScopeFilter(source),
        NoGdb(),
        TypeResolver(lambda _name: ""),
        journal=FakeJournal(batch(), batch(event(EventKind.MALLOC, result=A, size=8)), batch()),
        lines=CALLER.get,
    )
    journal = AllocationJournal(ins)
    journal.apply(frame(("main", "make")), step=1, prev_line=None)
    journal.apply(frame(("main", "make")), step=2, prev_line=3, closing=True)  # at "}"
    assert journal.returning == (A,)
    journal.apply(frame(("main",)), step=3, prev_line=4)
    assert not journal.returning


def test_allocation_on_a_plain_line_is_not_in_flight() -> None:
    _, journal = make(batch(), batch(event(EventKind.MALLOC, result=A, size=8)))
    journal.apply(frame(), step=1, prev_line=None)
    journal.apply(frame(), step=2, prev_line=MALLOC_LINE)
    assert not journal.returning


KEY = 0xD903FA0C9348E75F


def test_the_heap_takes_the_first_tcache_key_of_a_sound_batch_only() -> None:
    for spoiled in (batch(attached=False, tcache_key=KEY), batch(corrupt="bad", tcache_key=KEY)):
        ins, journal = make(spoiled)
        journal.apply(frame(), step=1, prev_line=None)
        assert ins.heap.tcache_key is None

    ins, journal = make(batch(tcache_key=KEY), batch(tcache_key=0x1234))
    journal.apply(frame(), step=1, prev_line=None)
    journal.apply(frame(), step=2, prev_line=None)
    assert ins.heap.tcache_key == KEY
