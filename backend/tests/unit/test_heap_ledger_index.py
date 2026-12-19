"""The ledger's per-state indexes answer exactly what a scan of every block would.

Each query below is checked against its full-scan definition over ``blocks()`` (the
ledger's first-sight order), list order included: the crawl seeds its frontier from
``freed_on`` / ``retained_orphans`` and leak cards sort stably, so order reaches the wire.
"""

from __future__ import annotations

import random

from tracelab.contracts.snapshot import AllocationSite, LeakSite
from tracelab.heap.lifecycle import BlockState, HeapBlock, HeapLedger

RETENTION = 3


def _site(size: int, step: int) -> AllocationSite:
    return AllocationSite(line=7, function="main", size=size, step=step)


def _leak(step: int) -> LeakSite:
    return LeakSite(line=9, function="main", step=step, kind="definite")


def _scan(ledger: HeapLedger, state: BlockState) -> list[HeapBlock]:
    return [b for b in ledger.blocks() if b.state is state]


def _assert_matches_scan(ledger: HeapLedger, step: int) -> None:
    allocated = _scan(ledger, BlockState.ALLOCATED)
    freed = _scan(ledger, BlockState.FREED)
    leaked = _scan(ledger, BlockState.LEAKED)
    assert ledger.tracked_live() == [b for b in allocated if b.size is not None]
    assert ledger.untracked_live() == [b for b in allocated if b.size is None]
    assert ledger.leaked_blocks() == leaked
    assert ledger.freed_blocks() == freed
    assert ledger.freed_on(step) == [b for b in freed if b.freed_at_step == step]
    assert ledger.retained_orphans(step, RETENTION) == [
        b for b in allocated if step - b.last_seen_step <= RETENTION
    ]
    stats = ledger.stats("complete")
    assert stats.untracked_blocks == len([b for b in allocated if b.size is None])
    assert stats.leaked_blocks == len([b for b in leaked if b.size is not None])
    assert stats.live_blocks == len([b for b in allocated if b.size is not None]) + len(
        [b for b in leaked if b.size is not None]
    )


def test_indexes_match_full_scans_through_random_transitions() -> None:
    rng = random.Random(20261219)  # noqa: S311 -- a seeded, reproducible sequence
    addresses = [f"0x{0x405000 + 0x20 * i:x}" for i in range(24)]
    ledger = HeapLedger()
    for step in range(1, 1500):
        address = rng.choice(addresses)
        op = rng.randrange(7)
        if op == 0:
            ledger.ensure(address, rng.choice(["struct Node", ""]), step)
        elif op == 1:
            ledger.record_allocation(address, rng.randrange(1, 64), _site(8, step))
        elif op == 2:
            ledger.mark_freed(address, step, freed_by=rng.choice([None, "p", "list->head"]))
        elif op == 3:
            ledger.mark_leaked(address, _leak(step))
        elif op == 4:
            refs = {a: 1 for a in rng.sample(addresses, 6)}
            expected = [
                b.address
                for b in _scan(ledger, BlockState.FREED)
                if b.freed_at_step != step and refs.get(b.address, 0) == 0
            ]
            assert ledger.purge_unreferenced(step, refs) == expected
        elif op == 5:
            ledger.release_by_realloc(address, step)
        else:
            block = ledger.get(address)
            if block is not None:
                block.last_seen_step = step
        _assert_matches_scan(ledger, step)


def test_a_reused_address_keeps_its_first_sight_position() -> None:
    ledger = HeapLedger()
    first, second = "0x405000", "0x405040"
    ledger.record_allocation(first, 16, _site(16, 1))
    ledger.record_allocation(second, 16, _site(16, 1))
    ledger.mark_freed(first, step=2)
    assert ledger.purge_unreferenced(3, {}) == [first]
    reused = ledger.record_allocation(first, 32, _site(32, 4))

    assert [b.address for b in ledger.tracked_live()] == [first, second]
    assert ledger.tracked_live()[0] is reused
    assert [b.address for b in ledger.retained_orphans(4, RETENTION)] == [first, second]


def test_purged_blocks_leave_every_active_index() -> None:
    ledger = HeapLedger()
    for i in range(50):
        address = f"0x{0x500000 + 0x20 * i:x}"
        ledger.record_allocation(address, 8, _site(8, 1))
        ledger.mark_freed(address, step=2)
    assert len(ledger.freed_blocks()) == 50
    assert len(ledger.purge_unreferenced(3, {})) == 50

    assert ledger.freed_blocks() == []
    assert ledger.tracked_live() == []
    assert ledger.untracked_live() == []
    assert ledger.retained_orphans(3, RETENTION) == []
    assert len(ledger.blocks()) == 50  # purged blocks stay known for stale-pointer replay
    assert all(ledger.is_released(b.address) for b in ledger.blocks())
