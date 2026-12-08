"""Pure interval reachability over tracked heap blocks and leak kind classification.

No GDB, sandbox or subprocess access: callers supply the block extents and the
words each block (or root region) contains.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import deque
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import Literal

from tracelab.contracts.snapshot import LeakKind


@dataclass(frozen=True, slots=True)
class Extent:
    start: int
    size: int


class BlockIndex:
    """Sorted block starts with bisect lookup.

    Blocks are distinct live allocations, so their extents are assumed not to
    overlap. A zero-sized block occupies one byte.
    """

    def __init__(self, extents: Iterable[Extent]) -> None:
        ordered = sorted(extents, key=lambda extent: extent.start)
        self._starts = [extent.start for extent in ordered]
        self._ends = [extent.start + max(extent.size, 1) for extent in ordered]
        self._known = frozenset(self._starts)

    def owner(self, word: int) -> tuple[int, bool] | None:
        """Return ``(block start, is_start_pointer)`` for the block containing ``word``."""
        slot = bisect_right(self._starts, word) - 1
        if slot < 0 or word >= self._ends[slot]:
            return None
        start = self._starts[slot]
        return start, word == start

    def __contains__(self, start: object) -> bool:
        return start in self._known


@dataclass(frozen=True, slots=True)
class Reach:
    reached: frozenset[int]
    """Blocks reachable through any pointer, interior ones included."""
    start_reached: frozenset[int]
    """Blocks reachable through chains of start pointers only."""


def _walk(
    index: BlockIndex,
    roots: Iterable[int],
    contents: Mapping[int, Iterable[int]],
    *,
    interior: bool,
) -> frozenset[int]:
    seen: set[int] = set()
    pending: deque[int] = deque()

    def visit(word: int) -> None:
        hit = index.owner(word)
        if hit is None or (not interior and not hit[1]) or hit[0] in seen:
            return
        seen.add(hit[0])
        pending.append(hit[0])

    for word in roots:
        visit(word)
    while pending:
        for word in contents.get(pending.popleft(), ()):
            visit(word)
    return frozenset(seen)


def reach(
    index: BlockIndex,
    roots: Iterable[int],
    contents: Mapping[int, Iterable[int]],
) -> Reach:
    """Blocks reachable from ``roots``, following the words of reached blocks only."""
    roots = list(roots)
    return Reach(
        reached=_walk(index, roots, contents, interior=True),
        start_reached=_walk(index, roots, contents, interior=False),
    )


def _components(edges: Mapping[int, set[int]]) -> list[list[int]]:
    """Strongly connected components via iterative Tarjan (safe for long chains)."""
    number: dict[int, int] = {}
    low: dict[int, int] = {}
    on_stack: set[int] = set()
    stack: list[int] = []
    components: list[list[int]] = []
    for root in sorted(edges):
        if root in number:
            continue
        number[root] = low[root] = len(number)
        stack.append(root)
        on_stack.add(root)
        work = [(root, iter(sorted(edges[root])))]
        while work:
            node, targets = work[-1]
            for target in targets:
                if target not in number:
                    number[target] = low[target] = len(number)
                    stack.append(target)
                    on_stack.add(target)
                    work.append((target, iter(sorted(edges[target]))))
                    break
                if target in on_stack:
                    low[node] = min(low[node], number[target])
            else:
                work.pop()
                if work:
                    parent = work[-1][0]
                    low[parent] = min(low[parent], low[node])
                if low[node] == number[node]:
                    group: list[int] = []
                    while True:
                        member = stack.pop()
                        on_stack.discard(member)
                        group.append(member)
                        if member == node:
                            break
                    components.append(group)
    return components


def leak_kinds(
    lost: Collection[int],
    index: BlockIndex,
    contents: Mapping[int, Iterable[int]],
) -> dict[int, LeakKind]:
    """Classify lost blocks as ``definite`` or ``indirect``.

    A block pointed to (start or interior) by another lost block is indirect.
    A group of lost blocks reachable only from itself (a cycle) has no definite
    member, so its lowest-address block is promoted.
    """
    members = set(lost)
    edges: dict[int, set[int]] = {start: set() for start in members}
    for start in members:
        for word in contents.get(start, ()):
            hit = index.owner(word)
            if hit is not None and hit[0] in members and hit[0] != start:
                edges[start].add(hit[0])

    pointed_to = {target for targets in edges.values() for target in targets}
    kinds: dict[int, LeakKind] = {
        start: "indirect" if start in pointed_to else "definite" for start in members
    }

    # A source component (nothing outside it points in) with no definite member
    # is a cycle: promote its lowest-address block.
    components = _components(edges)
    owner_of = {member: slot for slot, group in enumerate(components) for member in group}
    has_outside_parent = {
        owner_of[target]
        for start, targets in edges.items()
        for target in targets
        if owner_of[target] != owner_of[start]
    }
    for slot, group in enumerate(components):
        if slot not in has_outside_parent and all(kinds[m] == "indirect" for m in group):
            kinds[min(group)] = "definite"
    return kinds


def words_of(
    data: bytes,
    base: int,
    word_size: int,
    byteorder: Literal["little", "big"],
) -> list[int]:
    """Words aligned to ``word_size`` in address space that lie fully inside ``data``."""
    first = -base % word_size
    return [
        int.from_bytes(data[offset : offset + word_size], byteorder)
        for offset in range(first, len(data) - word_size + 1, word_size)
    ]
