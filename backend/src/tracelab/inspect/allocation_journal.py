"""Replay the allocator journal into the heap ledger.

The trace binary journals every allocator call the user's code makes (see
:mod:`tracelab.heap.journal`). At each stop :meth:`AllocationJournal.apply` reads the
records committed since the previous stop, with no GDB round trip, and replays them:

* an allocation records a tracked block with its exact size and the call-site line
  (the line-table entry of the wrapper's return address);
* ``free`` releases the block (``freed_via="free"``), named after the ``free()``
  argument when the line just executed pairs one-to-one with the journaled frees;
* ``realloc`` / ``reallocarray`` / ``getline`` growth release the old block and record
  the new one, also when it did not move (one free plus one allocation);
* a failed call changes nothing.

A missing, unattached, lossy or corrupt journal makes the ledger inexact, so no leak is
ever judged from an incomplete history.

A block allocated by a ``return`` line (``return calloc(n, size);``) is held only by
the return register at the stop on the function's closing brace: :attr:`returning`
lists those blocks so the leak pass roots them for that one stop.
"""

from __future__ import annotations

from tracelab.contracts.snapshot import AllocationSite
from tracelab.gdb.frames import FrameSnapshot
from tracelab.heap.journal import (
    REALLOCATING_KINDS,
    EventKind,
    JournalBatch,
    JournalEvent,
    LostFlag,
)
from tracelab.inspect.context import Inspectors


def _lost_names(lost: LostFlag) -> str:
    names = {
        LostFlag.OVERFLOW: "overflow",
        LostFlag.REENTRANT: "reentrant call",
        LostFlag.BEFORE_ATTACH: "allocation before attach",
        LostFlag.CHILD: "forked child",
    }
    return ", ".join(name for flag, name in names.items() if flag in lost)


class AllocationJournal:
    def __init__(self, ins: Inspectors) -> None:
        self.ins = ins
        self._previous_stack: tuple[str, ...] | None = None
        self.returning: tuple[int, ...] = ()
        """Blocks allocated since the previous stop when this stop is a closing brace: the
        function returns next, so a block may sit in the return register only."""
        self.allocated: tuple[int, ...] = ()
        """Blocks the records replayed at this stop allocated."""

    def apply(
        self, frame: FrameSnapshot, step: int, prev_line: int | None, *, closing: bool = False
    ) -> None:
        """Replay the records committed since the previous stop (``closing``: this stop is
        its function's closing brace).

        Must run before the frame is classified: the ledger replaces a released address
        handed out again, so the new block is not drawn as freed.
        """
        previous, self._previous_stack = self._previous_stack, frame.call_stack
        self.returning = self.allocated = ()
        batch = self._read()
        if batch is None:
            return
        self.allocated = tuple(
            e.result
            for e in batch.events
            if e.kind is not EventKind.FREE and not e.failed and e.result
        )
        line = prev_line if previous == frame.call_stack else None
        self._replay(batch, step, line)
        if closing:  # ``return`` statements of any shape, split over lines too
            self.returning = self.allocated

    def drain(self, step: int) -> None:
        """At the end of the trace: replay what is left; an uncommitted record is lost."""
        batch = self._read()
        if batch is None:
            return
        if batch.stalled:
            self.ins.heap.mark_inexact("allocation journal record left uncommitted at exit")
        self._replay(batch, step, None)

    def _read(self) -> JournalBatch | None:
        heap = self.ins.heap
        journal = self.ins.journal
        if journal is None:
            heap.mark_inexact("allocation journal unavailable")
            return None
        batch = journal.read_new()
        if batch.corrupt is not None:
            heap.mark_inexact(f"allocation journal corrupt: {batch.corrupt}")
        elif not batch.attached:
            heap.mark_inexact("allocation journal not attached")
        if batch.lost:
            heap.mark_inexact(f"allocation journal lost events ({_lost_names(batch.lost)})")
        heap.lagging = batch.in_flight
        sound = batch.attached and batch.corrupt is None
        if sound and heap.tcache_key is None and batch.tcache_key is not None:
            heap.tcache_key = batch.tcache_key  # learned once: a later change is corruption
        return batch

    def _replay(self, batch: JournalBatch, step: int, prev_line: int | None) -> None:
        names = self._free_names(batch.events, prev_line)
        frees = 0
        for event in batch.events:
            if event.kind is EventKind.FREE:
                name = names[frees] if names else None
                frees += 1
                self._free(event, step, name)
            else:
                self._allocate(event, step)

    def _free_names(
        self, events: tuple[JournalEvent, ...], prev_line: int | None
    ) -> tuple[str, ...] | None:
        """``free()`` argument names when the line just executed pairs with the events."""
        if prev_line is None or not events:
            return None
        if any(event.kind is not EventKind.FREE for event in events):
            return None
        exprs = self.ins.source.free_exprs(prev_line)
        return exprs if len(exprs) == len(events) else None

    def _free(self, event: JournalEvent, step: int, name: str | None) -> None:
        if event.arg == 0:
            return
        address = hex(event.arg)
        self.ins.heap.mark_freed(address, step, freed_by=name, via="free")
        self.ins.bounds.forget(address)

    def _allocate(self, event: JournalEvent, step: int) -> None:
        if event.failed:
            return  # nothing changed: a failed realloc keeps its old block
        heap = self.ins.heap
        if event.kind in REALLOCATING_KINDS and event.arg != 0:
            old = hex(event.arg)
            heap.release_by_realloc(old, step)
            self.ins.bounds.forget(old)
        if event.result == 0:
            return  # realloc(p, 0) released p and returned NULL
        address = hex(event.result)
        heap.record_allocation(address, event.size, self._site(event, step))
        self.ins.bounds.forget(address)

    def _site(self, event: JournalEvent, step: int) -> AllocationSite:
        line = self.ins.lines(event.caller)
        span = self.ins.source.function_at_line(line) if line else None
        return AllocationSite(
            line=line or 0,
            function=span.name if span is not None else "",
            size=event.size,
            step=step,
        )
