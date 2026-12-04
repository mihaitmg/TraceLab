"""Session-wide heap block ledger with a three-state lifecycle.

``ALLOCATED`` -> ``FREED`` -> ``PURGED``

* A block becomes ``FREED`` on the step its ``free()`` call executes. It stays
  visible on that step (rendered ``[FREED]``) and on every later step while any
  pointer still references it (``[FREED · DANGLING]``).
* A freed block that nothing references any more, on a later step, is ``PURGED``:
  it is no longer drawn but is remembered so stale addresses are not re-read.
* A freed or purged address that a pointer receives from ``malloc`` /
  ``calloc`` / ``realloc`` on the line that just executed starts a new
  ``ALLOCATED`` lifecycle (allocator address reuse).

Allocated blocks no longer reached from any root are kept on the canvas for a
few steps (function epilogues briefly drop the only reference) and then simply
stop being crawled; they are leaks, which the Valgrind audit reports.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum
from functools import lru_cache
from typing import Any

from tracelab.analysis.c_lexicon import leaf_name
from tracelab.contracts.snapshot import FreedVia, GraphEdge
from tracelab.heap.address_space import is_null_or_invalid_address

UNKNOWN_BLOCK_TYPE = "heap block"
"""Type of a block first seen when it is freed (a primitive buffer, typically)."""


class BlockState(StrEnum):
    ALLOCATED = "allocated"
    FREED = "freed"
    PURGED = "purged"


@dataclass(slots=True)
class HeapBlock:
    address: str
    type: str
    state: BlockState = BlockState.ALLOCATED
    fields: dict[str, Any] = field(default_factory=dict)
    label: str = ""
    self_ref_order: list[str] = field(default_factory=list)
    edges: list[GraphEdge] = field(default_factory=list)
    """Outgoing edges as last observed while allocated (replayed once freed)."""
    allocated_at_step: int = 0
    freed_at_step: int | None = None
    freed_by_var: str | None = None
    freed_by_expr: str | None = None
    """Pointer expression passed to the observed ``free()`` (``None``: release inferred)."""
    last_seen_step: int = 0
    observed_clean: bool = False
    """Contents were seen without allocator free-list metadata at least once."""

    @property
    def is_released(self) -> bool:
        return self.state is not BlockState.ALLOCATED

    @property
    def freed_via(self) -> FreedVia:
        """An observed ``free()`` call, or glibc tcache metadata found in the block."""
        return "free" if self.freed_by_expr else "tcache"


@lru_cache(maxsize=1024)
def _allocation_re(lvalue_leaf: str) -> re.Pattern[str]:
    esc = re.escape(lvalue_leaf)
    return re.compile(
        rf"\b{esc}\s*(?:\[[^\]]*\]\s*)*=(?!=)\s*(?:\([^()]*\)\s*)?(?:malloc|calloc|realloc)\s*\("
    )


def assigns_allocation(line_text: str, lvalue: str) -> bool:
    """True when ``line_text`` stores an allocator result into ``lvalue``'s leaf."""
    leaf = leaf_name(lvalue)
    return bool(leaf and line_text and _allocation_re(leaf).search(line_text))


class HeapLedger:
    def __init__(self) -> None:
        self._blocks: dict[str, HeapBlock] = {}

    # ------------------------------------------------------------------ queries
    def get(self, address: str) -> HeapBlock | None:
        return self._blocks.get(address)

    def __contains__(self, address: object) -> bool:
        return address in self._blocks

    def blocks(self) -> list[HeapBlock]:
        return list(self._blocks.values())

    def is_released(self, address: str | None) -> bool:
        """Freed or purged (any dereference would read allocator-owned memory)."""
        if not address or is_null_or_invalid_address(address):
            return False
        block = self._blocks.get(address)
        return block is not None and block.is_released

    def is_known(self, address: str) -> bool:
        return address in self._blocks

    # ------------------------------------------------------------------ transitions
    def ensure(self, address: str, type_name: str, step: int) -> HeapBlock:
        """The block at ``address``, creating an ``ALLOCATED`` entry on first sight."""
        block = self._blocks.get(address)
        if block is None:
            block = HeapBlock(
                address=address,
                type=type_name,
                label=type_name.removeprefix("struct "),
                allocated_at_step=step,
                last_seen_step=step,
            )
            self._blocks[address] = block
        elif not block.type or block.type == UNKNOWN_BLOCK_TYPE:
            block.type = type_name
        return block

    def reallocate(self, address: str, type_name: str, step: int) -> HeapBlock:
        """Start a new lifecycle for a released address handed out again."""
        block = HeapBlock(
            address=address,
            type=type_name,
            label=type_name.removeprefix("struct "),
            allocated_at_step=step,
            last_seen_step=step,
        )
        self._blocks[address] = block
        return block

    def forget(self, address: str) -> None:
        """Drop a released block whose address an allocator just handed out again.

        Whatever lives there now starts a new lifecycle the next time it is reached,
        so pointers to it are no longer dangling.
        """
        block = self._blocks.get(address)
        if block is not None and block.is_released:
            del self._blocks[address]

    def revive_if_reallocated(
        self, address: str, lvalue: str, type_name: str, step: int, prev_line_text: str
    ) -> bool:
        """Reallocate a released block when the line just executed allocated into ``lvalue``."""
        if not self.is_released(address) or not assigns_allocation(prev_line_text, lvalue):
            return False
        self.reallocate(address, type_name, step)
        return True

    def mark_freed(self, address: str, step: int, freed_by: str | None = None) -> HeapBlock | None:
        if is_null_or_invalid_address(address):
            return None
        by_var = leaf_name(freed_by) if freed_by else None
        block = self._blocks.get(address)
        if block is None:
            block = HeapBlock(
                address=address,
                type=UNKNOWN_BLOCK_TYPE,
                fields={"status": "FREED"},
                label="FREED",
                allocated_at_step=step,
                last_seen_step=step,
            )
            self._blocks[address] = block
        if block.state is BlockState.ALLOCATED:
            block.state = BlockState.FREED
            block.freed_at_step = step
        elif block.state is BlockState.PURGED:
            # Freeing a purged address again (double free): show it freed once more.
            block.state = BlockState.FREED
            block.freed_at_step = step
        if by_var:
            block.freed_by_var = by_var
            block.freed_by_expr = freed_by
        return block

    def purge_unreferenced(self, step: int, references: dict[str, int]) -> list[str]:
        """Move freed blocks nobody references (after their free step) to ``PURGED``."""
        purged: list[str] = []
        for address, block in self._blocks.items():
            if (
                block.state is BlockState.FREED
                and block.freed_at_step != step
                and references.get(address, 0) == 0
            ):
                block.state = BlockState.PURGED
                purged.append(address)
        return purged

    def freed_on(self, step: int) -> list[HeapBlock]:
        return [
            b
            for b in self._blocks.values()
            if b.state is BlockState.FREED and b.freed_at_step == step
        ]

    def retained_orphans(self, step: int, retention_steps: int) -> list[HeapBlock]:
        """Allocated blocks seen within the last ``retention_steps`` steps."""
        return [
            b
            for b in self._blocks.values()
            if b.state is BlockState.ALLOCATED and step - b.last_seen_step <= retention_steps
        ]
