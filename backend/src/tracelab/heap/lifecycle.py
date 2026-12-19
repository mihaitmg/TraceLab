"""Session-wide heap block ledger with a three-state lifecycle.

``ALLOCATED`` -> ``FREED`` -> ``PURGED``

* A block becomes ``FREED`` on the step its ``free()`` call executes. It stays
  visible on that step (rendered ``[FREED]``) and on every later step while any
  pointer still references it (``[FREED · DANGLING]``).
* A freed block that nothing references any more, on a later step, is ``PURGED``:
  it is no longer drawn but is remembered so stale addresses are not re-read.
* A freed or purged address an allocator hands out again (the allocator journal
  records it) starts a new ``ALLOCATED`` lifecycle (allocator address reuse).

Allocated blocks no longer reached from any root are kept on the canvas for a
few steps (function epilogues briefly drop the only reference) and then simply
stop being crawled.

The ledger is also the single owner of proven block sizes, allocation sites and
the heap counters (:class:`~tracelab.heap.accounting.HeapCounters`). A block is
*tracked* once :meth:`HeapLedger.record_allocation` saw the size an allocator was
asked for (the allocator journal reports every allocation the user's code makes); a
block the crawler merely reached is *untracked*: it is drawn, never counted in bytes.
``LEAKED`` is a terminal state set by the leak detector; the only way out is an
observed ``free()``, which proves that verdict wrong.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from tracelab.analysis.c_lexicon import leaf_name
from tracelab.contracts.snapshot import (
    AllocationSite,
    FreedVia,
    GraphEdge,
    HeapStats,
    LeakCheck,
    LeakKind,
    LeakSite,
)
from tracelab.heap.accounting import HeapCounters
from tracelab.heap.address_space import is_null_or_invalid_address
from tracelab.heap.state_index import StateIndex

logger = logging.getLogger(__name__)

UNKNOWN_BLOCK_TYPE = "heap block"
"""Type of a block first seen when it is freed (a primitive buffer, typically)."""


class BlockState(StrEnum):
    ALLOCATED = "allocated"
    FREED = "freed"
    PURGED = "purged"
    LEAKED = "leaked"


_LIVE_STATES = (BlockState.ALLOCATED, BlockState.LEAKED)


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
    last_members: Mapping[str, str] | None = None
    """The members as GDB printed them when the block was last crawled live."""
    size: int | None = None
    """Requested size in bytes, proven when the allocation was observed (``None``: untracked)."""
    allocation: AllocationSite | None = None
    leak: LeakSite | None = None
    holder: str | None = None
    """Expression that referenced the block when it was last proven reachable."""
    last_reachable_step: int | None = None
    release_via: FreedVia | None = None
    pinned: str | None = None
    """Why a library may hold the block (``putenv``, ``setvbuf``): never judged lost."""

    @property
    def is_released(self) -> bool:
        return self.state in (BlockState.FREED, BlockState.PURGED)

    @property
    def freed_via(self) -> FreedVia:
        """How the block was released: a stored cause, an observed ``free()``, or tcache."""
        if self.release_via is not None:
            return self.release_via
        return "free" if self.freed_by_expr else "tcache"


@dataclass(frozen=True, slots=True)
class BlockExtent:
    """The tracked block holding an address, and how far into it the address points."""

    start: str
    size: int
    """Requested size in bytes."""
    offset: int
    released: bool
    """The block was freed (or purged): nothing in it may be read."""
    struct_type: str | None = None
    """The struct the crawler found in the block (``None``: an untyped buffer). A pointer
    into a struct reaches one member, never an array running to the block's end."""


def _as_address(text: str) -> int | None:
    try:
        return int(text, 16)
    except ValueError:
        return None


def _struct(block: HeapBlock) -> str | None:
    return block.type if block.type and block.type != UNKNOWN_BLOCK_TYPE else None


def before_window(block: HeapBlock) -> bool:
    """Allocated before a recording window opened and never proven reachable since: a
    loss of such a block may have happened out of sight, on no known line."""
    allocation = block.allocation
    return allocation is not None and allocation.step == 0 and block.last_reachable_step is None


def before_window_site(kind: LeakKind) -> LeakSite:
    """The leak site of a block lost before a recording window: step 0, no line."""
    return LeakSite(line=0, function="", step=0, kind=kind, holder="")


class HeapLedger:
    def __init__(self) -> None:
        self._blocks: dict[str, HeapBlock] = {}
        self._rank: dict[str, int] = {}
        """First-sight rank of every address: the order of ``_blocks`` and of each index."""
        self._by_state: dict[BlockState, StateIndex[HeapBlock]] = {
            state: StateIndex(self._rank)
            for state in (BlockState.ALLOCATED, BlockState.FREED, BlockState.LEAKED)
        }
        """The blocks in each active state; purged ones are only in ``_blocks``."""
        self._counters = HeapCounters()
        self._inexact_reason: str | None = None
        self._roots_hidden_reason: str | None = None
        self._span: tuple[int, int] | None = None
        """``[low, high)`` covering every tracked block ever recorded (extent fast path)."""
        self.lagging = False
        """At this stop an allocator call is still in progress (a signal handler or library
        callback interrupted it): the ledger may lag the heap until it returns."""
        self.tcache_key: int | None = None
        """The word glibc writes into every chunk it puts on a tcache bin, once the
        allocation journal learned it (:mod:`tracelab.heap.tcache`)."""

    # ------------------------------------------------------------------ queries
    def get(self, address: str) -> HeapBlock | None:
        return self._blocks.get(address)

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

    def proven_size(self, address: str) -> int | None:
        """Byte size of a tracked block that is still allocated (or leaked), else ``None``.

        ``None`` too once the ledger is inexact: a lost free and a reuse of the address
        would leave a stale size, so no bound is proven any more.
        """
        block = self._blocks.get(address)
        if not self.exact or block is None or block.size is None:
            return None
        return block.size if block.state in (BlockState.ALLOCATED, BlockState.LEAKED) else None

    def extent(self, address: str) -> BlockExtent | None:
        """The tracked block ``address`` points into (its start or an interior byte).

        A live block wins over released ones covering the same bytes (the allocator
        reused them). ``None`` when no block with a proven size holds the address, or
        once the ledger is inexact (a lost free would leave a stale extent).
        """
        if not self.exact or is_null_or_invalid_address(address):
            return None
        value = _as_address(address)
        if value is None:
            return None
        held = self._blocks.get(address)
        if held is not None and not held.is_released:
            if held.size is None:
                return None  # live but allocated out of sight: nothing is proven
            return BlockExtent(address, held.size, 0, released=False, struct_type=_struct(held))
        if self._span is None or not self._span[0] <= value < self._span[1]:
            return None  # outside every tracked block (a stack or global buffer)
        for state in _LIVE_STATES:  # a live interior pointer: O(live), never O(purged)
            for block in self._by_state[state].values():
                start = _as_address(block.address)
                if (
                    block.size is not None
                    and start is not None
                    and start <= value < start + block.size
                ):
                    return BlockExtent(
                        block.address, block.size, value - start, False, _struct(block)
                    )
        # No live block holds it: the first released one does, unless a live block of
        # unknown size was handed the same bytes (only a full scan sees purged blocks).
        released: BlockExtent | None = None
        untracked_live: list[int] = []
        for block in self._blocks.values():
            start = _as_address(block.address)
            if start is None or start > value:
                continue
            if block.size is None:
                if not block.is_released:
                    untracked_live.append(start)
                continue
            if released is None and block.is_released and value < start + block.size:
                released = BlockExtent(
                    block.address, block.size, value - start, True, _struct(block)
                )
        if released is not None:
            floor = int(released.start, 16)
            if any(floor <= start for start in untracked_live):
                return None  # a live block of unknown size reuses the freed bytes
        return released

    def _widen_span(self, address: str, size: int) -> None:
        start = _as_address(address)
        if start is None:
            return
        end = start + max(size, 1)
        low, high = self._span or (start, end)
        self._span = (min(low, start), max(high, end))

    def tracked_live(self) -> list[HeapBlock]:
        """Allocated blocks with a proven size (leak candidates), leaked ones excluded."""
        return [b for b in self._by_state[BlockState.ALLOCATED].values() if b.size is not None]

    def untracked_live(self) -> list[HeapBlock]:
        """Allocated blocks the crawler reached but no allocation was observed for."""
        return [b for b in self._by_state[BlockState.ALLOCATED].values() if b.size is None]

    def leaked_blocks(self) -> list[HeapBlock]:
        return self._by_state[BlockState.LEAKED].values()

    def freed_blocks(self) -> list[HeapBlock]:
        """Freed blocks not yet purged (still drawn, or still referenced)."""
        return self._by_state[BlockState.FREED].values()

    def pin(self, address: str, reason: str) -> None:
        """A library may keep ``address`` (a tracked live block's start): it counts as
        reached from now on. The first reason is kept; other addresses are ignored."""
        block = self._blocks.get(address)
        if block is not None and block.state is BlockState.ALLOCATED and block.pinned is None:
            block.pinned = reason

    # ------------------------------------------------------------------ exactness
    @property
    def exact(self) -> bool:
        """False once code ran that the trace cannot observe (frees may be missing)."""
        return self._inexact_reason is None

    @property
    def inexact_reason(self) -> str | None:
        return self._inexact_reason

    def mark_inexact(self, reason: str) -> None:
        """Give up exact accounting for the rest of the session; the first reason is kept."""
        if self._inexact_reason is None:
            self._inexact_reason = reason
            logger.info("heap ledger is no longer exact: %s", reason)

    @property
    def roots_hidden_reason(self) -> str | None:
        """Why some roots can no longer be inspected (accounting stays exact), or ``None``."""
        return self._roots_hidden_reason

    def hide_roots(self, reason: str) -> None:
        """Pointers may live where no scan reads (another thread's stack, thread-local
        storage): no leak verdict from now on. Sticky; the first reason is kept."""
        if self._roots_hidden_reason is None:
            self._roots_hidden_reason = reason
            logger.info("heap roots are hidden: %s", reason)

    def stats(self, leak_check: LeakCheck) -> HeapStats:
        """Counters of the tracked blocks; also folds the live bytes into the peak.

        Leaked blocks are still allocated memory, so they count in the live bytes (and
        the peak) as well as in the leaked bytes, as Memcheck counts "in use at exit".
        """
        leaked = [b for b in self.leaked_blocks() if b.size is not None]
        live = [*self.tracked_live(), *leaked]
        early = [b for b in leaked if b.leak is not None and b.leak.step == 0]
        live_bytes = sum(b.size or 0 for b in live)
        self._counters.observe_live(live_bytes)
        counters = self._counters
        return HeapStats(
            live_bytes=live_bytes,
            live_blocks=len(live),
            total_allocated_bytes=counters.total_allocated_bytes,
            total_allocs=counters.total_allocs,
            total_freed_bytes=counters.total_freed_bytes,
            total_frees=counters.total_frees,
            leaked_bytes=sum(b.size or 0 for b in leaked),
            leaked_blocks=len(leaked),
            lost_before_window_bytes=sum(b.size or 0 for b in early),
            lost_before_window_blocks=len(early),
            peak_bytes=counters.peak_bytes,
            untracked_blocks=len(self.untracked_live()),
            leak_check=leak_check,
        )

    # ------------------------------------------------------------------ transitions
    def _put(self, block: HeapBlock) -> None:
        """Hold ``block`` at its address, replacing any earlier block there."""
        address = block.address
        held = self._blocks.get(address)
        if held is not None and held.state is not BlockState.PURGED:
            self._by_state[held.state].discard(address)
        self._rank.setdefault(address, len(self._rank))
        self._blocks[address] = block
        if block.state is not BlockState.PURGED:
            self._by_state[block.state].add(block)

    def _move(self, block: HeapBlock, state: BlockState) -> None:
        """The one place a held block changes state (keeps the indexes in step)."""
        if block.state is not BlockState.PURGED:
            self._by_state[block.state].discard(block.address)
        block.state = state
        if state is not BlockState.PURGED:
            self._by_state[state].add(block)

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
            self._put(block)
        elif not block.type or block.type == UNKNOWN_BLOCK_TYPE:
            block.type = type_name
        return block

    def record_allocation(self, address: str, size: int, site: AllocationSite) -> HeapBlock:
        """Start a fresh, tracked lifecycle at ``address`` and count one allocation.

        An address an allocator hands out again (after a ``free()``, or ``realloc`` in
        place) replaces whatever the ledger held there: pointers to it are no longer
        dangling. The type is filled in when the crawler first reaches the block.

        An address the ledger still holds as a live tracked block proves that block was
        released out of sight, so the ledger stops claiming exactness.
        """
        held = self._blocks.get(address)
        if held is not None and held.size is not None and held.state in _LIVE_STATES:
            logger.warning(
                "allocator returned %s at step %s, still %s in the ledger",
                address,
                site.step,
                held.state.value,
            )
            self.mark_inexact(f"allocator returned live block {address} at step {site.step}")
        block = HeapBlock(
            address=address,
            type="",
            allocated_at_step=site.step,
            last_seen_step=site.step,
            size=size,
            allocation=site,
        )
        self._put(block)
        self._counters.on_alloc(size)
        self._widen_span(address, size)
        return block

    def release_by_realloc(self, address: str, step: int) -> HeapBlock | None:
        """``realloc`` gave the block back: it is ``FREED`` (counted as one free)."""
        return self.mark_freed(address, step, via="realloc")

    def mark_leaked(self, address: str, site: LeakSite) -> None:
        block = self._blocks.get(address)
        if block is None or block.state is not BlockState.ALLOCATED:
            return
        self._move(block, BlockState.LEAKED)
        block.leak = site
        block.holder = site.holder

    def mark_freed(
        self,
        address: str,
        step: int,
        freed_by: str | None = None,
        via: FreedVia | None = None,
    ) -> HeapBlock | None:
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
            self._put(block)
        elif not block.type:
            block.type = UNKNOWN_BLOCK_TYPE
            block.label = "FREED"
        if block.state in (BlockState.ALLOCATED, BlockState.LEAKED):
            if block.size is not None:
                self._counters.on_free(block.size)
            if block.state is BlockState.LEAKED:
                logger.warning(
                    "block %s reported leaked at step %s was freed at step %s",
                    address,
                    block.leak.step if block.leak else "?",
                    step,
                )
                block.leak = None
            self._move(block, BlockState.FREED)
            block.freed_at_step = step
        elif block.state is BlockState.PURGED:
            # Freeing a purged address again (double free): show it freed once more.
            self._move(block, BlockState.FREED)
            block.freed_at_step = step
        if via is not None:
            block.release_via = via
        if by_var:
            block.freed_by_var = by_var
            block.freed_by_expr = freed_by
        return block

    def purge_unreferenced(self, step: int, references: dict[str, int]) -> list[str]:
        """Move freed blocks nobody references (after their free step) to ``PURGED``."""
        purged: list[str] = []
        for block in self.freed_blocks():
            if block.freed_at_step != step and references.get(block.address, 0) == 0:
                self._move(block, BlockState.PURGED)
                purged.append(block.address)
        return purged

    def freed_on(self, step: int) -> list[HeapBlock]:
        return [b for b in self.freed_blocks() if b.freed_at_step == step]

    def retained_orphans(self, step: int, retention_steps: int) -> list[HeapBlock]:
        """Allocated blocks seen within the last ``retention_steps`` steps."""
        return [
            b
            for b in self._by_state[BlockState.ALLOCATED].values()
            if step - b.last_seen_step <= retention_steps
        ]
