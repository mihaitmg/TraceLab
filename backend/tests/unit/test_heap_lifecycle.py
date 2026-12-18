from __future__ import annotations

import logging
from collections.abc import Callable

import pytest

from tracelab.contracts.snapshot import AllocationSite, LeakSite
from tracelab.heap.lifecycle import BlockState, HeapLedger
from tracelab.heap.tcache import holds_free_list_entry, looks_tcache_poisoned

ADDR = "0x4052a0"
OTHER = "0x4052c0"


def _state(ledger: HeapLedger) -> BlockState:
    block = ledger.get(ADDR)
    assert block is not None
    return block.state


def test_three_state_lifecycle() -> None:
    ledger = HeapLedger()
    block = ledger.ensure(ADDR, "struct Item", step=1)
    assert _state(ledger) is BlockState.ALLOCATED
    assert block.label == "Item"
    assert not ledger.is_released(ADDR)

    ledger.mark_freed(ADDR, step=4, freed_by="list->head")
    assert _state(ledger) is BlockState.FREED
    assert block.freed_by_var == "head"
    assert block.freed_by_expr == "list->head"
    assert ledger.freed_on(4) == [block]
    assert ledger.is_released(ADDR)

    # Visible (not purged) on the step the free executed, even if unreferenced.
    assert ledger.purge_unreferenced(4, {}) == []
    # Still referenced afterwards: dangling, stays FREED.
    assert ledger.purge_unreferenced(5, {ADDR: 1}) == []
    assert _state(ledger) is BlockState.FREED
    # Unreferenced on a later step: purged, but still "released".
    assert ledger.purge_unreferenced(6, {}) == [ADDR]
    assert _state(ledger) is BlockState.PURGED
    assert ledger.is_released(ADDR)


def test_free_of_unknown_address_creates_freed_block() -> None:
    ledger = HeapLedger()
    block = ledger.mark_freed(ADDR, step=2, freed_by="buf")
    assert block is not None
    assert block.state is BlockState.FREED
    assert block.fields == {"status": "FREED"}
    assert ledger.mark_freed("0x0", step=2) is None


def test_allocation_at_a_freed_address_starts_new_lifecycle() -> None:
    ledger = HeapLedger()
    ledger.ensure(ADDR, "struct Item", step=1)
    ledger.mark_freed(ADDR, step=2)
    ledger.record_allocation(ADDR, 24, _site(24, 3))
    block = ledger.get(ADDR)
    assert block is not None
    assert block.state is BlockState.ALLOCATED
    assert block.allocated_at_step == 3
    assert not block.observed_clean
    assert ledger.exact


def test_journaled_free_without_a_name_is_via_free_not_tcache() -> None:
    ledger = HeapLedger()
    ledger.record_allocation(ADDR, 16, _site(16))
    block = ledger.mark_freed(ADDR, step=2, via="free")
    assert block is not None
    assert block.freed_by_expr is None
    assert block.freed_via == "free"


def test_zero_byte_block_is_tracked_and_counted() -> None:
    ledger = HeapLedger()
    ledger.record_allocation(ADDR, 0, _site(0))
    stats = ledger.stats("complete")
    assert (stats.live_blocks, stats.live_bytes, stats.total_allocs) == (1, 0, 1)
    assert ledger.proven_size(ADDR) == 0


def test_orphan_retention_window() -> None:
    ledger = HeapLedger()
    block = ledger.ensure(ADDR, "struct Item", step=1)
    block.last_seen_step = 5
    assert ledger.retained_orphans(8, retention_steps=3) == [block]
    assert ledger.retained_orphans(9, retention_steps=3) == []


def _known(addresses: set[str]) -> Callable[[str], bool]:
    return lambda addr: addr in addresses


ALIGNMENTS = {"struct Item *": 8, "int *": 4, "short *": 2, "char *": 1}


def _poisoned(
    fields: dict[str, str],
    types: dict[str, str],
    known: set[str] | None = None,
    address: str = ADDR,
    confirmed: bool = False,
) -> bool:
    return looks_tcache_poisoned(
        address,
        fields,
        types,
        _known(known or set()),
        alignment_of=lambda decl: ALIGNMENTS.get(decl, 1),
        confirm=lambda: confirmed,
    )


def test_tcache_empty_bin_safe_link() -> None:
    key = int(ADDR, 16) >> 12
    types = {"next": "struct Item *", "key": "int"}
    assert _poisoned({"next": hex(key), "key": "7"}, types)


@pytest.mark.parametrize(
    ("raw", "decl"),
    [(str(int(ADDR, 16) >> 12 | 2 << 32), "long"), (hex(int(ADDR, 16) >> 12 | 2 << 32), "Item *")],
)
def test_a_64_bit_first_word_is_an_empty_bin_only_when_it_equals_the_page(
    raw: str, decl: str
) -> None:
    """An empty bin's link is ``addr >> 12`` itself: high bits beside the page are data."""
    assert not _poisoned({"first": raw, "n": "0"}, {"first": decl, "n": "int"}, confirmed=True)


def test_tcache_safe_link_decoding_to_known_chunk() -> None:
    encoded = (int(ADDR, 16) >> 12) ^ int(OTHER, 16)
    fields, types = {"value": str(encoded)}, {"value": "long"}
    assert _poisoned(fields, types, {OTHER}, confirmed=True)
    assert not _poisoned(fields, types, {OTHER})


@pytest.mark.parametrize("decl", ["int", "long", "unsigned int"])
def test_a_number_is_a_safe_link_only_when_the_chunk_itself_confirms_it(decl: str) -> None:
    """A counter passes through the block's page number (``0x405`` is 1029)."""
    fields, types = {"id": str(int(ADDR, 16) >> 12), "n": "0"}, {"id": decl, "n": "int"}
    assert _poisoned(fields, types, confirmed=True)
    assert not _poisoned(fields, types)


def _head(first: int, second: int) -> bytes:
    return first.to_bytes(8, "little") + second.to_bytes(8, "little")


PAGE = int(ADDR, 16) >> 12
TCACHE_KEY = 0xD903FA0C9348E75F


@pytest.mark.parametrize(
    ("first", "second", "known", "expected"),
    [
        (PAGE, TCACHE_KEY, set(), True),  # the only entry of its bin
        (PAGE ^ 0x405060, TCACHE_KEY, set(), True),  # linked to a chunk of the same page
        (PAGE ^ 0x406010, TCACHE_KEY, {"0x406010"}, True),
        (PAGE ^ 0x406010, TCACHE_KEY, set(), False),
        (PAGE ^ 0x405068, TCACHE_KEY, set(), False),  # no chunk is 8-byte aligned only
        (PAGE | 2 << 32, TCACHE_KEY, set(), False),  # {id = 1029, kind = 2}
        (PAGE, 0, set(), False),
        (PAGE, 0x4052C0, set(), False),  # a live pointer beside the number
        (PAGE, 3 | 4 << 32, set(), False),
    ],
)
def test_a_free_list_entry_is_a_link_and_a_key(
    first: int, second: int, known: set[str], expected: bool
) -> None:
    assert holds_free_list_entry(ADDR, _head(first, second), _known(known)) is expected


MINUS_ONE_AND_A_HALF = 0xBFF8000000000000  # the bits of the double -1.5


@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [
        (PAGE, TCACHE_KEY, True),
        (PAGE ^ 0x406010, TCACHE_KEY, True),  # an exact key needs no link to vouch for it
        (PAGE, MINUS_ONE_AND_A_HALF, False),  # {count = page, total = -1.5}, a live struct
        (PAGE, 0xFFFFFFFFFFFFFFFF, False),  # {first = page, last = -1}
        (PAGE, TCACHE_KEY ^ 1, False),
    ],
)
def test_with_the_process_key_known_only_that_key_marks_a_free_list_entry(
    first: int, second: int, expected: bool
) -> None:
    head = _head(first, second)
    assert holds_free_list_entry(ADDR, head, _known(set()), key=TCACHE_KEY) is expected


def test_a_chunk_nobody_could_read_confirms_nothing() -> None:
    assert not holds_free_list_entry(ADDR, None, _known(set()))
    assert not holds_free_list_entry(ADDR, bytes(8), _known(set()))
    assert not holds_free_list_entry(ADDR, None, _known(set()), key=TCACHE_KEY)


def test_tcache_safe_link_in_a_pointer_is_misaligned_for_what_it_points_at() -> None:
    encoded = (int(ADDR, 16) >> 12) ^ int(OTHER, 16)
    fields, types = {"next": hex(encoded), "v": "1"}, {"next": "struct Item *", "v": "int"}
    assert _poisoned(fields, types, {OTHER})
    assert _poisoned(fields, types)  # the next chunk may be one nobody tracks


def test_tcache_key_in_pointer_field_is_misaligned() -> None:
    fields = {"id": "3", "next": "0x7a3f19c2b5d1e00b"}
    types = {"id": "int", "next": "struct Item *"}
    assert _poisoned(fields, types)


def test_pointers_inside_an_untagged_member_are_no_tcache_link() -> None:
    fields = {"n": "1", "<anonymous 1>": "{p = 0x405013, q = 2}"}
    types = {"n": "int", "<anonymous 1>": "struct { long *p; int q; }"}
    assert not _poisoned(fields, types)


def test_a_function_address_is_no_tcache_link() -> None:
    """Code has no alignment a data pointer must have."""
    fields = {"n": "1", "run": "0x401137 <visit>"}
    types = {"n": "int", "run": "int (*)(int)"}
    assert not _poisoned(fields, types)


def test_clean_struct_is_not_poisoned() -> None:
    fields = {"id": "3", "next": OTHER, "name": "0x402005"}
    types = {"id": "int", "next": "struct Item *", "name": "char *"}
    assert not _poisoned(fields, types, {OTHER})


@pytest.mark.parametrize(
    ("decl", "value"),
    [
        ("int *", "0x4052c4"),  # &data[1]
        ("short *", "0x4052c2"),
        ("byte *", "0x4052c1"),  # typedef unsigned char byte;
        ("Cursor", "0x4052c1"),  # typedef char *Cursor;
        ("char *", "0x406010"),  # the offset older glibc kept its tcache header at
        ("struct Item *", "0x404010 <defaults>"),
    ],
)
def test_a_live_cursor_is_no_tcache_metadata(decl: str, value: str) -> None:
    assert not _poisoned({"n": "3", "cur": value}, {"n": "int", "cur": decl})


@pytest.mark.parametrize(
    ("address", "decl", "value"),
    [
        (ADDR, "char *", '0x4052c5 "tail"'),  # decodes to 0x4056c0, in the block's page
        (ADDR, "Cursor", '0x4052c5 "tail"'),
        ("0x4042a0", "int *", "0x4042c4"),
        ("0x4102a0", "struct Item *", "0x4102c0"),  # an ordinary next link, page 0x410
    ],
)
def test_a_live_pointer_first_member_is_no_safe_link(address: str, decl: str, value: str) -> None:
    """In the block's own page a live pointer can decode to a chunk address by chance."""
    decoded = hex((int(address, 16) >> 12) ^ int(value.split(maxsplit=1)[0], 16))
    fields, types = {"cur": value, "n": "1"}, {"cur": decl, "n": "int"}
    assert not _poisoned(fields, types, address=address)
    assert not _poisoned(fields, types, {decoded}, address=address)


# --------------------------------------------------------------------------- accounting
def _site(size: int, step: int = 1) -> AllocationSite:
    return AllocationSite(line=7, function="main", size=size, step=step)


def _ledger_with_two() -> HeapLedger:
    ledger = HeapLedger()
    ledger.record_allocation(ADDR, 16, _site(16))
    ledger.record_allocation(OTHER, 64, _site(64))
    return ledger


def test_record_allocation_counts_bytes_and_blocks() -> None:
    stats = _ledger_with_two().stats("complete")
    assert (stats.total_allocs, stats.total_allocated_bytes) == (2, 80)
    assert (stats.live_bytes, stats.live_blocks) == (80, 2)


def test_free_of_tracked_block_updates_freed_totals() -> None:
    ledger = _ledger_with_two()
    ledger.mark_freed(ADDR, 3, freed_by="a")
    stats = ledger.stats("complete")
    assert (stats.total_frees, stats.total_freed_bytes, stats.live_bytes) == (1, 16, 64)


def test_double_free_counts_once() -> None:
    ledger = _ledger_with_two()
    ledger.mark_freed(ADDR, 3, freed_by="a")
    ledger.mark_freed(ADDR, 4, freed_by="a")
    assert ledger.stats("complete").total_frees == 1


def test_realloc_counts_free_plus_alloc() -> None:
    ledger = _ledger_with_two()
    old = ledger.release_by_realloc(ADDR, 3)
    ledger.record_allocation("0x405400", 256, _site(256, 3))
    stats = ledger.stats("complete")
    assert (stats.total_allocs, stats.total_frees) == (3, 1)
    assert old is not None
    assert old.freed_via == "realloc"
    assert ledger.proven_size("0x405400") == 256


def test_realloc_in_place_restarts_lifecycle() -> None:
    ledger = HeapLedger()
    ledger.record_allocation(ADDR, 16, _site(16))
    ledger.release_by_realloc(ADDR, 3)
    block = ledger.record_allocation(ADDR, 256, _site(256, 3))
    stats = ledger.stats("complete")
    assert (stats.live_blocks, stats.total_allocs, stats.total_frees) == (1, 2, 1)
    assert block.size == 256
    assert ledger.get(ADDR) is block


def test_peak_tracks_highest_live_bytes_at_stats() -> None:
    ledger = HeapLedger()
    ledger.record_allocation(ADDR, 100, _site(100))
    assert ledger.stats("complete").peak_bytes == 100
    ledger.mark_freed(ADDR, 2, freed_by="p")
    ledger.record_allocation(OTHER, 50, _site(50))
    assert ledger.stats("complete").peak_bytes == 100


def test_mark_leaked_then_observed_free_moves_bytes_out_of_leaked(
    caplog: pytest.LogCaptureFixture,
) -> None:
    ledger = HeapLedger()
    ledger.record_allocation(ADDR, 16, _site(16))
    ledger.mark_leaked(ADDR, LeakSite(line=9, function="main", step=4, kind="definite"))
    assert ledger.stats("complete").leaked_bytes == 16
    assert ledger.proven_size(ADDR) == 16
    assert not ledger.is_released(ADDR)
    with caplog.at_level(logging.WARNING):
        ledger.mark_freed(ADDR, 6, freed_by="p")
    stats = ledger.stats("complete")
    assert (stats.leaked_bytes, stats.total_frees) == (0, 1)
    assert any(r.levelno == logging.WARNING for r in caplog.records)


def test_leaked_blocks_stay_in_live_bytes_and_peak() -> None:
    # Like Memcheck's "in use": a lost block is still allocated memory.
    ledger = _ledger_with_two()
    ledger.mark_leaked(ADDR, LeakSite(line=9, function="main", step=4, kind="definite"))
    stats = ledger.stats("complete")
    assert (stats.live_bytes, stats.live_blocks) == (80, 2)
    assert (stats.leaked_bytes, stats.leaked_blocks) == (16, 1)
    assert stats.peak_bytes == 80
    assert [b.address for b in ledger.tracked_live()] == [OTHER]


def test_untracked_block_from_crawl_not_counted() -> None:
    ledger = HeapLedger()
    ledger.ensure(ADDR, "struct Item", 1)
    stats = ledger.stats("complete")
    assert (stats.untracked_blocks, stats.live_bytes, stats.live_blocks) == (1, 0, 0)


def test_mark_inexact_is_sticky_and_keeps_first_reason() -> None:
    ledger = HeapLedger()
    exact_before = ledger.exact
    assert exact_before
    assert ledger.inexact_reason is None
    ledger.mark_inexact("first")
    ledger.mark_inexact("second")
    assert not ledger.exact
    assert ledger.inexact_reason == "first"


def test_proven_size_only_for_allocated_or_leaked() -> None:
    ledger = _ledger_with_two()
    ledger.ensure("0x405800", "struct Item", 1)
    ledger.mark_freed(OTHER, 2, freed_by="b")
    assert ledger.proven_size(ADDR) == 16
    assert ledger.proven_size(OTHER) is None
    assert ledger.proven_size("0x405800") is None
    assert ledger.proven_size("0x999999") is None


def test_an_inexact_ledger_proves_no_size() -> None:
    """After lost journal events a reused address may keep a stale size: no bound at all."""
    ledger = HeapLedger()
    ledger.record_allocation(ADDR, 16, _site(16))
    assert ledger.proven_size(ADDR) == 16
    ledger.mark_inexact("allocation journal lost events (overflow)")
    assert ledger.proven_size(ADDR) is None
