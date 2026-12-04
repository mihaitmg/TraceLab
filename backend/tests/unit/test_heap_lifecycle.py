from __future__ import annotations

from collections.abc import Callable

import pytest

from tracelab.heap.lifecycle import BlockState, HeapLedger, assigns_allocation
from tracelab.heap.tcache import looks_tcache_poisoned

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


def test_reallocation_on_previous_line_starts_new_lifecycle() -> None:
    ledger = HeapLedger()
    ledger.ensure(ADDR, "struct Item", step=1)
    ledger.mark_freed(ADDR, step=2)
    assert not ledger.revive_if_reallocated(ADDR, "p", "struct Item", 3, "p->next = q;")
    assert ledger.revive_if_reallocated(
        ADDR, "main#0:p", "struct Item", 3, "Item *p = (Item *)malloc(sizeof(Item));"
    )
    block = ledger.get(ADDR)
    assert block is not None
    assert block.state is BlockState.ALLOCATED
    assert block.allocated_at_step == 3
    assert not block.observed_clean


@pytest.mark.parametrize(
    ("line", "lvalue", "expected"),
    [
        ("n = malloc(sizeof *n);", "n", True),
        ("Node *n = (Node *)calloc(1, sizeof(Node));", "n", True),
        ("g->adj[i] = malloc(4 * sizeof(int));", "g->adj", True),
        ("list->head = realloc(list->head, 8);", "list->head", True),
        ("n == malloc(4);", "n", False),
        ("m = xmalloc(4);", "m", False),
        ("other = malloc(4);", "n", False),
    ],
)
def test_assigns_allocation(line: str, lvalue: str, expected: bool) -> None:
    assert assigns_allocation(line, lvalue) is expected


def test_orphan_retention_window() -> None:
    ledger = HeapLedger()
    block = ledger.ensure(ADDR, "struct Item", step=1)
    block.last_seen_step = 5
    assert ledger.retained_orphans(8, retention_steps=3) == [block]
    assert ledger.retained_orphans(9, retention_steps=3) == []


def _known(addresses: set[str]) -> Callable[[str], bool]:
    return lambda addr: addr in addresses


def test_tcache_empty_bin_safe_link() -> None:
    key = int(ADDR, 16) >> 12
    fields = {"next": hex(key), "key": "7"}
    types = {"next": "struct Item *", "key": "int"}
    assert looks_tcache_poisoned(ADDR, fields, types, _known(set()))


def test_tcache_safe_link_decoding_to_known_chunk() -> None:
    key = int(ADDR, 16) >> 12
    encoded = key ^ int(OTHER, 16)
    fields = {"value": str(encoded)}
    assert looks_tcache_poisoned(ADDR, fields, {"value": "long"}, _known({OTHER}))


def test_tcache_key_in_pointer_field_is_misaligned() -> None:
    fields = {"id": "3", "next": "0x7a3f19c2b5d1e00b"}
    types = {"id": "int", "next": "struct Item *"}
    assert looks_tcache_poisoned(ADDR, fields, types, _known(set()))


def test_clean_struct_is_not_poisoned() -> None:
    fields = {"id": "3", "next": OTHER, "name": "0x402005"}
    types = {"id": "int", "next": "struct Item *", "name": "char *"}
    assert not looks_tcache_poisoned(ADDR, fields, types, _known({OTHER}))
