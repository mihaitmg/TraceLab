"""Journal ABI v2: full laps spill out of the file inside GDB, so the ledger stays exact."""

from __future__ import annotations

import pytest

from tracelab.config import Settings

from .heap_trace import HeapTrace, heap_trace

pytestmark = pytest.mark.integration


def _assert_exact(run: HeapTrace, allocations: int) -> None:
    assert run.completed.exit_code == 0
    final = run.heap(run.snapshots[-1])
    assert final.total_allocs == allocations
    assert final.total_frees == allocations - 1
    assert final.untracked_blocks == 0
    drop = run.line("kept = NULL;")
    before_drop = [s for s in run.snapshots if s.line <= drop]
    assert before_drop
    assert {run.heap(s).leak_check for s in before_drop} == {"complete"}
    (leak,) = run.leaks
    assert leak.line == drop


def test_over_mode_spills_200k_events_without_losing_one(settings: Settings) -> None:
    run = heap_trace("journal_spill_heavy.c", settings, mode="over", stdin="200000\n")
    _assert_exact(run, 200_001)


def test_into_mode_spills_many_small_laps_while_stepping(settings: Settings) -> None:
    small = settings.model_copy(update={"alloc_journal_capacity": 64})
    run = heap_trace("journal_spill_heavy.c", small, mode="into", stdin="100\n")
    _assert_exact(run, 101)


def test_past_the_spill_cap_the_ledger_is_reported_lost_not_wrong(settings: Settings) -> None:
    capped = settings.model_copy(
        update={"alloc_journal_capacity": 64, "alloc_journal_spill_max_records": 64}
    )
    run = heap_trace("journal_spill_heavy.c", capped, mode="over", stdin="1000\n")
    assert run.completed.exit_code == 0
    final = run.heap(run.snapshots[-1])
    assert final.leak_check != "complete"
    assert run.leaks == []  # an overflowed ledger never invents a leak
