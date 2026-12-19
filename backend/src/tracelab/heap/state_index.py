"""The ledger's blocks in one lifecycle state, kept in the ledger's first-sight order.

The ledger never forgets an address (purged blocks back stale-pointer replay), so a query
that scanned every block would cost O(blocks ever seen) on each step. An index holds only
the blocks currently in its state; it yields them in the order a scan of the ledger would
(by each address's first-sight rank), re-sorting lazily only after an address re-entered
out of order (an allocator handing back an old address).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol


class _Addressed(Protocol):
    @property
    def address(self) -> str: ...


class StateIndex[B: _Addressed]:
    __slots__ = ("_blocks", "_in_order", "_last_rank", "_rank")

    def __init__(self, rank: Mapping[str, int]) -> None:
        self._rank = rank
        """First-sight rank of every address the ledger holds (shared, never shrinks)."""
        self._blocks: dict[str, B] = {}
        self._last_rank = -1
        self._in_order = True

    def add(self, block: B) -> None:
        address = block.address
        if address not in self._blocks:
            rank = self._rank[address]
            if rank < self._last_rank:
                self._in_order = False
            else:
                self._last_rank = rank
        self._blocks[address] = block

    def discard(self, address: str) -> None:
        self._blocks.pop(address, None)

    def values(self) -> list[B]:
        """The blocks in first-sight order (a copy: the caller may change states)."""
        if not self._in_order:
            rank = self._rank
            self._blocks = dict(sorted(self._blocks.items(), key=lambda item: rank[item[0]]))
            self._last_rank = rank[next(reversed(self._blocks))] if self._blocks else -1
            self._in_order = True
        return list(self._blocks.values())
