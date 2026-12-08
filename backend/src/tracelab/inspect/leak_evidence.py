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

import math
import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from tracelab.contracts.snapshot import ArrayElement, ArraySnapshot, CompoundElement, Scalar
from tracelab.dwarf.ptype_parser import array_base_type, strip_qualifiers
from tracelab.dwarf.type_resolver import TypeKind, TypeResolver
from tracelab.gdb.frames import FrameSnapshot, FrameVar
from tracelab.gdb.mi_values import parse_scalar
from tracelab.heap.address_space import BUFFER_STACK_SPAN, extract_hex_address, host_layout
from tracelab.heap.lifecycle import BlockState, HeapBlock, HeapLedger
from tracelab.heap.reachability import BlockIndex, Extent
from tracelab.inspect.classifier import ClassifiedFrame, display_name
from tracelab.inspect.context import Inspectors
from tracelab.inspect.crawl_state import CrawlResult, DecodedBlock

HIDDEN_POINTER_NESTING = 2
"""``pointer_nesting`` from which a stack aggregate hides a pointer from every source."""
_DIMENSION_RE = re.compile(r"\[(\d*)\]")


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
    """A visible aggregate local may hold a pointer no source shows: a nested struct or
    union member, a struct value the crawl did not decode, struct array elements (only
    their scalar fields are listed), or array slots the inspected arrays do not cover."""
    suspects: set[int] = field(default_factory=set)
    """Root words whose declared target may itself hold pointers (``struct Node **``)."""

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
    frame, types = stop.frame, ins.types
    decoded = decoded_by_start(stop.crawl)
    covered = {(a.name, a.frame_depth): _slots_listed(a) for a in stop.arrays}
    scoped = [(var, frame.depth - var.frame_level) for var in frame.variables]
    scoped += [(var, scope.depth) for scope in frame.callers for var in scope.variables]
    for var, depth in scoped:
        if var.value is None:  # an aggregate: its members are not in the frame listing
            if _hides_pointer(var, depth, stop, types=types, covered=covered, decoded=decoded):
                evidence.hidden_stack_pointer = True
            continue
        word = scalar_word(var.value)
        if word is not None:
            evidence.root(word, display_name(var.name))
            if _points_at_pointers(var.type, types):
                evidence.suspects.add(word)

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
        suspect = _points_at_pointers(array.element_type, types)
        labelled: list[tuple[int, str]] = [
            (word, f"{array.name}[{slot}]")
            for slot, element in enumerate(array.elements)
            for word in _element_words(element)
        ]
        labelled += [
            (word, f"{array.name}[{row_idx}][{col_idx}]")
            for row_idx, row in enumerate(array.rows or ())
            for col_idx, item in enumerate(row)
            if (word := scalar_word(item)) is not None
        ]
        for word, label in labelled:
            evidence.root(word, label)
            if suspect:
                evidence.suspects.add(word)

    for start, block in live_blocks(ins.heap).items():
        if not completely_decoded(block, decoded.get(start), type_sizes):
            evidence.opaque.add(start)
    return evidence


def _slots_listed(array: ArraySnapshot) -> int:
    return sum(len(row) for row in array.rows) if array.rows else len(array.elements)


def _points_at_pointers(decl: str, types: TypeResolver) -> bool:
    """A data pointer whose target type may hold pointers (``void *`` may hold anything)."""
    clean = strip_qualifiers(decl)
    if "(" in clean or "[" in clean or not clean.endswith("*"):
        return False
    target = clean[:-1].strip()
    return (
        target == "void"
        or types.pointer_nesting(target) is not None
        or _unresolved_struct(target, types)
    )


def _unresolved_struct(decl: str, types: TypeResolver) -> bool:
    """A struct type whose layout ``ptype`` could not give: it may hold anything."""
    info = types.resolve(decl)
    return info.kind is TypeKind.STRUCT_VAL and not types.struct_fields(info.target)


def _hides_pointer(
    var: FrameVar,
    depth: int,
    stop: StopEvidence,
    *,
    types: TypeResolver,
    covered: Mapping[tuple[str, int], int],
    decoded: Mapping[int, DecodedBlock],
) -> bool:
    """The aggregate ``var`` (in the frame at ``depth``) may hold a pointer no source shows."""
    decl = strip_qualifiers(var.type)
    base = array_base_type(decl)
    nesting = types.pointer_nesting(decl)
    if nesting is None:  # no pointer inside, unless the type could not be resolved at all
        return _unresolved_struct(base, types)
    if nesting >= HIDDEN_POINTER_NESTING:
        return True
    if base == decl:  # a struct value: only a crawled root of the leaf frame shows its members
        root = stop.classified.struct_roots.get(var.name) if depth == stop.frame.depth else None
        return root is None or address_of(root[0]) not in decoded
    if types.pointer_nesting(base) != 0:  # struct elements: arrays list scalar fields only
        return True
    dims = [int(n) if n else 0 for n in _DIMENSION_RE.findall(decl)]
    return covered.get((display_name(var.name), depth), 0) < math.prod(dims) or 0 in dims


def untracked_containers(
    heap: HeapLedger, index: BlockIndex, decoded: Mapping[int, DecodedBlock]
) -> dict[int, list[int]]:
    """Untracked live blocks the crawl decoded completely, by start: their words lead on."""
    containers: dict[int, list[int]] = {}
    for block in heap.blocks():
        if block.state is not BlockState.ALLOCATED or block.size is not None:
            continue
        address = address_of(block.address)
        entry = decoded.get(address) if address is not None else None
        if (
            address is not None
            and entry is not None
            and entry.complete
            and index.owner(address) is None
        ):
            containers[address] = entry.words
    return containers


@dataclass(frozen=True, slots=True)
class ContainerZone:
    """Where memory holding pointers nobody decoded may live.

    Two ranges: the brk heap, ``[data_end, data_end + brk_span)``, and the
    shared-library / ``mmap`` window below the stack, where glibc places big blocks.
    The brk bound assumes what :mod:`tracelab.heap.address_space` assumes, that address
    randomisation is off, so the heap starts right after ``.bss``; and that the
    inferior's ``RLIMIT_AS`` (``brk_span``) caps how far it can grow. Below ``data_end``
    lie small integers, the executable image and the data region (which E4 reads whole);
    between the two ranges nothing can be mapped. Text such as ``"walk"`` read as a word
    lands there, so it never passes for a pointer.
    """

    data_end: int
    brk_span: int

    def __contains__(self, word: object) -> bool:
        if not isinstance(word, int):
            return False
        if self.data_end <= word < self.data_end + self.brk_span:
            return True
        layout = host_layout()
        return layout.mapping_floor <= word < layout.user_top - BUFFER_STACK_SPAN


def unreadable_container_reached(
    decoded: Mapping[int, DecodedBlock],
    heap: HeapLedger,
    index: BlockIndex,
    zone: ContainerZone,
    *,
    seen: Collection[int],
    suspects: Iterable[int],
) -> bool:
    """The evidence reached a live container whose words are not all known.

    ``seen`` holds every address the evidence reached (root words, words of reached
    blocks, crawl holders); ``suspects`` the words that may point at a container
    nobody decoded (pointer roots aimed at pointers, raw and opaque words). True for:

    * an untracked block, seen without a complete decoded entry;
    * a seen container outside the tracked blocks (a stack struct, an untracked
      block) whose decoded entry is incomplete;
    * a suspect word inside the ``zone``, outside every tracked
      block, not released and not a completely decoded container: an untracked pointer
      table (brk or ``mmap``-ed), for instance.

    A lost verdict would then depend on words nobody could read.
    """

    def known(address: int) -> bool:
        entry = decoded.get(address)
        return entry is not None and entry.complete

    for block in heap.blocks():
        if block.state is BlockState.ALLOCATED and block.size is None:
            address = address_of(block.address)
            if address is not None and address in seen and not known(address):
                return True
    for address, entry in decoded.items():
        if not entry.complete and index.owner(address) is None and address in seen:
            return True
    return any(
        word in zone
        and index.owner(word) is None
        and not known(word)
        and not heap.is_released(hex(word))
        for word in suspects
    )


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
