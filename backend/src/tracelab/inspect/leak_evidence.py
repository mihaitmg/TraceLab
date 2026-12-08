"""Reachability evidence one stop has already read (E1 to E3) and cached raw block words (E5).

* **E1:** the value of every visible scalar or pointer variable, leaf and cached callers.
* **E2:** the words the pointer crawl decoded per container. Words of a tracked live
  block are its *contents* (followed only once the block is reached); words of any
  other container (a stack or data struct, an untracked heap block) are roots.
* **E3:** pointer and integer elements of the inspected arrays.

A tracked block is *opaque* unless the crawl decoded it completely and its type spans
the whole allocation; the detector reads opaque blocks raw (E5) on candidate steps and
keeps their words in :class:`RawWordCache` until the heap may have changed.

Gathering evidence sends no debugger command: it only re-reads this stop's results.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from tracelab.contracts.snapshot import ArrayElement, ArraySnapshot, CompoundElement, Scalar
from tracelab.gdb.frames import FrameSnapshot
from tracelab.gdb.mi_values import parse_scalar
from tracelab.heap.address_space import extract_hex_address, is_valid_heap_or_data_address
from tracelab.heap.lifecycle import BlockState, HeapBlock, HeapLedger
from tracelab.heap.reachability import BlockIndex, Extent
from tracelab.inspect.classifier import ClassifiedFrame, display_name
from tracelab.inspect.context import Inspectors
from tracelab.inspect.crawl_state import CrawlResult, DecodedBlock

HIDDEN_POINTER_NESTING = 2
"""``pointer_nesting`` from which a stack aggregate hides a pointer from every source."""


@dataclass(frozen=True, slots=True)
class StopEvidence:
    """What the inspection passes of one stop produced, as the leak pass consumes it."""

    frame: FrameSnapshot
    classified: ClassifiedFrame
    arrays: Sequence[ArraySnapshot]
    crawl: CrawlResult | None


@dataclass(slots=True)
class Evidence:
    roots: dict[int, str] = field(default_factory=dict)
    """Root word -> holder label (variable display name or crawl path)."""
    contents: dict[int, list[int]] = field(default_factory=dict)
    """Tracked block start -> words known this step."""
    opaque: set[int] = field(default_factory=set)
    """Tracked live blocks whose words are not completely known."""
    hidden_stack_pointer: bool = False
    """A visible aggregate local has ``pointer_nesting >= 2``."""

    def root(self, word: int, label: str) -> None:
        self.roots.setdefault(word, label)


def address_of(text: str) -> int | None:
    """``0x4052a0`` -> its integer value (``None`` when it is not hexadecimal)."""
    try:
        return int(text, 16)
    except ValueError:
        return None


def scalar_word(value: Scalar | None) -> int | None:
    """A pointer or integer value as a word (``None`` for NULL, floats and text)."""
    if isinstance(value, bool) or value is None or isinstance(value, float):
        return None
    if isinstance(value, int):
        return value
    address = extract_hex_address(value)
    if address is not None:
        return int(address, 16)
    parsed = parse_scalar(value)
    return parsed if isinstance(parsed, int) and not isinstance(parsed, bool) else None


def decoded_by_start(crawl: CrawlResult | None) -> dict[int, DecodedBlock]:
    """The crawl's decoded containers keyed by integer address."""
    if crawl is None:
        return {}
    keyed: dict[int, DecodedBlock] = {}
    for key, block in crawl.decoded.items():
        address = address_of(key)
        if address is not None:
            keyed[address] = block
    return keyed


def live_blocks(heap: HeapLedger) -> dict[int, HeapBlock]:
    """Tracked live blocks (leak candidates) by integer start."""
    live: dict[int, HeapBlock] = {}
    for block in heap.tracked_live():
        start = address_of(block.address)
        if start is not None:
            live[start] = block
    return live


def block_index(live: Mapping[int, HeapBlock]) -> BlockIndex:
    return BlockIndex(Extent(start, block.size or 0) for start, block in live.items())


def crawl_holders(crawl: CrawlResult) -> dict[int, str]:
    """The crawl's shortest paths from a frame variable, keyed by integer address."""
    return {a: path for key, path in crawl.holders.items() if (a := address_of(key)) is not None}


def completely_decoded(
    block: HeapBlock, decoded: DecodedBlock | None, type_sizes: Mapping[str, int]
) -> bool:
    """Every word of the tracked ``block`` is known: decoded in full over its whole size."""
    size = block.size or 0
    if size == 0:
        return True
    return decoded is not None and decoded.complete and type_sizes.get(block.type, 0) >= size


def collect_evidence(
    stop: StopEvidence,
    ins: Inspectors,
    index: BlockIndex,
    type_sizes: Mapping[str, int],
) -> Evidence:
    evidence = Evidence()
    frame = stop.frame
    for var in (*frame.variables, *(v for scope in frame.callers for v in scope.variables)):
        if var.value is None:  # an aggregate: its members are not in the frame listing
            nesting = ins.types.pointer_nesting(var.type)
            if nesting is not None and nesting >= HIDDEN_POINTER_NESTING:
                evidence.hidden_stack_pointer = True
            continue
        word = scalar_word(var.value)
        if word is not None:
            evidence.root(word, display_name(var.name))

    crawl = stop.crawl
    if crawl is not None:
        for key, container in crawl.decoded.items():
            address = address_of(key)
            if address is None:
                continue
            hit = index.owner(address)
            if hit is not None:
                evidence.contents.setdefault(hit[0], []).extend(container.words)
                continue
            label = crawl.holders.get(key, key)
            for word in container.words:
                evidence.root(word, label)

    for array in stop.arrays:
        for slot, element in enumerate(array.elements):
            for word in _element_words(element):
                evidence.root(word, f"{array.name}[{slot}]")
        for row_idx, row in enumerate(array.rows or ()):
            for col_idx, item in enumerate(row):
                word = scalar_word(item)
                if word is not None:
                    evidence.root(word, f"{array.name}[{row_idx}][{col_idx}]")

    decoded = decoded_by_start(crawl)
    for start, block in live_blocks(ins.heap).items():
        if not completely_decoded(block, decoded.get(start), type_sizes):
            evidence.opaque.add(start)
    return evidence


def unreadable_container_reached(
    crawl: CrawlResult,
    heap: HeapLedger,
    index: BlockIndex,
    data_end: int,
    *,
    touched: Collection[int],
    reached: Collection[int],
) -> bool:
    """The evidence reached a live container whose words are not all known.

    ``touched`` holds every root word and every word of a ``reached`` tracked block;
    the crawl's holders were reached from frame variables. A container counts when it
    is an untracked block without a complete decoded entry, an incomplete container
    that is not tracked (a stack struct, an untracked block), or a reached tracked one
    the crawl decoded incompletely that points into heap memory past the data region
    nobody decoded (an untracked pointer table). A lost verdict would then depend on
    words nobody could read.
    """
    decoded = decoded_by_start(crawl)
    holders = crawl_holders(crawl)

    def seen(address: int) -> bool:
        return address in holders or address in touched

    def known(address: int) -> bool:
        entry = decoded.get(address)
        return entry is not None and entry.complete

    for block in heap.blocks():
        if block.state is BlockState.ALLOCATED and block.size is None:
            address = address_of(block.address)
            if address is not None and seen(address) and not known(address):
                return True

    def unread_heap(word: int) -> bool:
        return (
            word >= data_end
            and is_valid_heap_or_data_address(hex(word))
            and index.owner(word) is None
            and not heap.is_released(hex(word))
            and not known(word)
        )

    for address, entry in decoded.items():
        if entry.complete:
            continue
        hit = index.owner(address)
        if hit is None:
            if seen(address):
                return True
        elif hit[0] in reached and any(unread_heap(word) for word in entry.words):
            return True
    return False


def _element_words(element: ArrayElement) -> Iterable[int]:
    values: list[Scalar | None]
    if isinstance(element, CompoundElement):
        values = [element.address, *element.fields.values()]
    else:
        values = [element]
    return (w for w in map(scalar_word, values) if w is not None)


class RawWordCache:
    """Raw words of tracked blocks (E5), valid until the heap may have been written."""

    def __init__(self) -> None:
        self._words: dict[int, list[int]] = {}

    def __len__(self) -> int:
        return len(self._words)

    def get(self, start: int) -> list[int] | None:
        return self._words.get(start)

    def put(self, start: int, words: list[int]) -> None:
        self._words[start] = words

    def forget(self, start: int) -> None:
        self._words.pop(start, None)

    def invalidate_all(self) -> None:
        self._words.clear()
