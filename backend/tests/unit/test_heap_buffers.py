"""Lengths of ``T *`` heap buffers proven by the heap ledger, and allocation-size parsing."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import ClassVar, NoReturn

import pytest

from tracelab.analysis.buffer_bounds import BufferBoundsInferer, allocation_size_identifiers
from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.context import StopContext
from tracelab.analysis.index_cursors import IndexCursorAnalyzer
from tracelab.contracts.snapshot import AllocationSite, LeakSite
from tracelab.heap.lifecycle import BlockExtent, HeapLedger
from tracelab.inspect.heap_buffers import HeapBufferSizer

BASE = 0x4052A0
"""A tracked block of 20 bytes starts here."""


def _site(size: int) -> AllocationSite:
    return AllocationSite(line=3, function="main", size=size, step=1)


def _ledger(size: int = 20) -> HeapLedger:
    ledger = HeapLedger()
    ledger.record_allocation(hex(BASE), size, _site(size))
    return ledger


# --------------------------------------------------------------------------- ledger extents
def test_extent_of_a_block_start() -> None:
    assert _ledger().extent(hex(BASE)) == BlockExtent(hex(BASE), 20, 0, released=False)


def test_extent_of_an_interior_pointer() -> None:
    assert _ledger().extent(hex(BASE + 8)) == BlockExtent(hex(BASE), 20, 8, released=False)


def test_one_past_the_end_is_outside_the_block() -> None:
    assert _ledger().extent(hex(BASE + 20)) is None
    assert _ledger().extent(hex(BASE - 4)) is None


def test_extent_of_a_freed_block_is_released() -> None:
    ledger = _ledger()
    ledger.mark_freed(hex(BASE), 2, freed_by="v")
    extent = ledger.extent(hex(BASE + 4))
    assert extent is not None
    assert extent.released


def test_a_live_block_reusing_freed_memory_wins() -> None:
    ledger = _ledger(32)
    ledger.mark_freed(hex(BASE), 2, freed_by="v")
    ledger.record_allocation(hex(BASE + 16), 8, _site(8))
    assert ledger.extent(hex(BASE + 20)) == BlockExtent(hex(BASE + 16), 8, 4, released=False)


def test_extent_names_the_struct_a_block_holds() -> None:
    ledger = _ledger(16)
    ledger.ensure(hex(BASE), "struct Stats", 2)  # the crawler typed it
    extent = ledger.extent(hex(BASE + 4))
    assert extent is not None
    assert extent.struct_type == "struct Stats"
    assert _ledger().extent(hex(BASE)) == BlockExtent(hex(BASE), 20, 0, released=False)


def test_a_live_untracked_block_wins_over_freed_memory_it_reuses() -> None:
    ledger = _ledger(64)
    ledger.mark_freed(hex(BASE), 2, freed_by="v")
    ledger.ensure(hex(BASE + 16), "struct Hidden", 3)  # allocated out of the journal's sight
    assert ledger.extent(hex(BASE + 16)) is None  # its own start
    assert ledger.extent(hex(BASE + 24)) is None  # inside it, size unknown
    released = ledger.extent(hex(BASE + 8))  # before it: still the freed block
    assert released is not None
    assert released.released


class _NoScan(dict[str, object]):
    def values(self) -> NoReturn:
        raise AssertionError("extent scanned every block")


def test_addresses_outside_every_tracked_block_return_without_a_scan() -> None:
    ledger = _ledger()
    ledger.record_allocation(hex(BASE + 0x100), 8, _site(8))
    blocks = ledger._blocks  # observe the scan
    ledger._blocks = _NoScan(blocks)  # type: ignore[assignment]
    assert ledger.extent("0x7ffffffde000") is None  # a stack array passed as T *
    assert ledger.extent(hex(BASE - 0x40)) is None
    assert ledger.extent(hex(BASE + 0x108)) is None  # one past the last block


def _purged_history(ledger: HeapLedger, count: int = 64) -> None:
    """``count`` blocks above BASE that were allocated, freed and purged (TL-017)."""
    for n in range(count):
        address = hex(BASE + 0x1000 + 0x20 * n)
        ledger.record_allocation(address, 16, _site(16))
        ledger.mark_freed(address, 2, freed_by="v")
    assert len(ledger.purge_unreferenced(3, {})) == count


def test_a_live_interior_pointer_resolves_without_scanning_purged_blocks() -> None:
    ledger = _ledger()
    _purged_history(ledger)
    ledger._blocks = _NoScan(ledger._blocks)  # type: ignore[assignment]
    assert ledger.extent(hex(BASE + 8)) == BlockExtent(hex(BASE), 20, 8, released=False)


def test_a_leaked_interior_pointer_resolves_without_scanning_purged_blocks() -> None:
    ledger = _ledger()
    _purged_history(ledger)
    ledger.mark_leaked(hex(BASE), LeakSite(line=4, function="main", step=3, kind="definite"))
    ledger._blocks = _NoScan(ledger._blocks)  # type: ignore[assignment]
    assert ledger.extent(hex(BASE + 12)) == BlockExtent(hex(BASE), 20, 12, released=False)


def test_a_purged_interior_pointer_still_falls_back_to_released_blocks() -> None:
    ledger = _ledger()
    _purged_history(ledger, count=2)
    extent = ledger.extent(hex(BASE + 0x1000 + 0x20 + 4))
    assert extent == BlockExtent(hex(BASE + 0x1020), 16, 4, released=True)


def test_blocks_without_a_proven_size_or_an_inexact_ledger_prove_nothing() -> None:
    ledger = HeapLedger()
    ledger.ensure(hex(BASE), "struct Node", 1)  # reached by the crawler, never journaled
    assert ledger.extent(hex(BASE)) is None
    tracked = _ledger()
    tracked.mark_inexact("lost a free")
    assert tracked.extent(hex(BASE)) is None


def test_null_and_garbage_addresses_have_no_extent() -> None:
    ledger = _ledger()
    assert ledger.extent("0x0") is None
    assert ledger.extent("not an address") is None


# --------------------------------------------------------------------------- sizer
class SizeofEvaluator:
    """Answers ``sizeof(T)`` for known types and records every query."""

    SIZES: ClassVar[dict[str, int]] = {
        "int": 4,
        "double": 8,
        "short": 2,
        "char": 1,
        "unsigned char": 1,
    }

    def __init__(self) -> None:
        self.queries: list[str] = []

    def evaluate_int(self, expr: str) -> int | None:
        self.queries.append(expr)
        spelled = expr.removeprefix("sizeof(").removesuffix(")").removeprefix("const ")
        return self.SIZES.get(spelled)

    def evaluate(self, expr: str) -> str | None:  # pragma: no cover - protocol filler
        return None

    def evaluate_many(self, exprs: Iterable[str]) -> dict[str, str | None]:  # pragma: no cover
        return {}

    def read_memory_many(
        self, ranges: Sequence[tuple[int, int]]
    ) -> dict[tuple[int, int], bytes | None]:  # pragma: no cover - protocol filler
        return {}


SUBSCRIPTED = """\
int main(void) {
    char *buf = malloc(8);
    char *name = strdup("x");
    buf[0] = 'a';
    return 0;
}
"""


def _sizer(ledger: HeapLedger, src: str = SUBSCRIPTED) -> tuple[HeapBufferSizer, SizeofEvaluator]:
    source = CSourceIndex(src)
    bounds = BufferBoundsInferer(
        source, IndexCursorAnalyzer(source), max_struct_buffer_elements=64, max_array_elements=256
    )
    evaluator = SizeofEvaluator()
    return HeapBufferSizer(ledger, evaluator, bounds), evaluator


def test_length_is_the_block_size_over_the_element_size() -> None:
    sizer, _ = _sizer(_ledger(20))
    assert sizer.length(hex(BASE), "int", "v") == 5
    assert sizer.length(hex(BASE), "short", "v") == 10


def test_interior_pointer_counts_the_elements_left_in_its_block() -> None:
    sizer, _ = _sizer(_ledger(20))
    assert sizer.length(hex(BASE + 8), "int", "middle") == 3


def test_partial_trailing_element_is_dropped() -> None:
    sizer, _ = _sizer(_ledger(10))
    assert sizer.length(hex(BASE), "int", "v") == 2


def test_block_smaller_than_one_element_is_proven_empty() -> None:
    sizer, _ = _sizer(_ledger(3))
    assert sizer.length(hex(BASE), "int", "tiny") == 0
    assert sizer.length(hex(BASE), "double", "tiny") == 0


def test_released_block_is_proven_empty() -> None:
    ledger = _ledger()
    ledger.mark_freed(hex(BASE), 2, freed_by="v")
    sizer, _ = _sizer(ledger)
    assert sizer.length(hex(BASE + 4), "int", "middle") == 0


def test_pointer_into_a_struct_block_falls_back_to_inference() -> None:
    ledger = _ledger(16)
    ledger.ensure(hex(BASE), "struct Stats", 2)
    sizer, _ = _sizer(ledger)
    assert sizer.length(hex(BASE), "int", "first") is None  # &stats->hits
    assert sizer.length(hex(BASE + 4), "int", "items") is None  # bag->items


def test_untracked_address_falls_back_to_inference() -> None:
    sizer, _ = _sizer(_ledger())
    assert sizer.length(hex(BASE + 0x1000), "int", "v") is None


def test_unknown_element_size_falls_back_to_inference() -> None:
    sizer, _ = _sizer(_ledger())
    assert sizer.length(hex(BASE), "struct Opaque", "v") is None


def test_element_sizes_are_measured_once_per_type() -> None:
    sizer, evaluator = _sizer(_ledger())
    for _ in range(3):
        sizer.length(hex(BASE), "int", "v")
        sizer.length(hex(BASE), "struct Opaque", "w")
    assert evaluator.queries == ["sizeof(int)", "sizeof(struct Opaque)"]


@pytest.mark.parametrize("elem_type", ["char", "unsigned char", "const char"])
def test_character_pointers_need_a_subscript_to_be_sized_by_the_ledger(elem_type: str) -> None:
    sizer, _ = _sizer(_ledger(9))
    assert sizer.length(hex(BASE), elem_type, "name") is None  # a string: existing policy
    assert sizer.length(hex(BASE), elem_type, "buf") == 9


# --------------------------------------------------------------------------- size expressions
@pytest.mark.parametrize(
    ("statement", "expected"),
    [
        ("int *v = malloc(sizeof(int) * n);", ["n"]),
        ("int *v = malloc(sizeof *v * n);", ["n"]),
        ("int *v = malloc(n * sizeof(int));", ["n"]),
        ("int *v = (int *)malloc(sizeof(int) * cap);", ["cap"]),
        ("int *v = malloc(sizeof(int) * CAP);", ["CAP"]),
        ("int *v = malloc(5 * sizeof(int));", []),
        ("int *v = calloc(5, sizeof(int));", []),
        ("int *v = calloc(count, sizeof *v);", ["count"]),
        ("v = realloc(v, sizeof(int) * cap);", ["cap"]),
        ("v = realloc(v, sizeof *v * (cap + extra));", ["cap", "extra"]),
        ("node->items = malloc(sizeof(*node->items) * node->cap);", ["node", "cap"]),
        ("int *v = malloc(sizeof(struct Pair) * pairs);", ["pairs"]),
        ("v = malloc(n * sizeof(((struct S *)0)->f));", ["n"]),
        ("v = malloc(sizeof (((struct S *)(0))->arr[0]) * (n + 1));", ["n"]),
        ("v = malloc(count * sizeof(*(v)));", ["count"]),
    ],
)
def test_allocation_size_identifiers(statement: str, expected: list[str]) -> None:
    leaf = "items" if "items" in statement else "v"
    assert allocation_size_identifiers(statement, leaf) == expected


def test_alloc_candidates_see_past_a_leading_sizeof() -> None:
    src = CSourceIndex(
        "int main(void) {\n    int n = 4;\n    int *v = malloc(sizeof(int) * n);\n"
        "    v[0] = 1;\n    return 0;\n}\n"
    )
    bounds = BufferBoundsInferer(
        src, IndexCursorAnalyzer(src), max_struct_buffer_elements=64, max_array_elements=256
    )
    assert bounds.alloc_candidates("v") == ["n"]
    assert bounds.infer(StopContext("main", 4, ("main",)), "v", {}, {"n": 4}) == 4
