"""Allocation tracking: the byte size and site of every block a line allocates.

Before the program steps over a line, :meth:`AllocationTracker.capture` evaluates
the size of each ``lvalue = malloc / calloc / realloc (...)`` on it (and the old
pointer of a ``realloc``), in one batch. At the next stop,
:meth:`AllocationTracker.resolve` reads the pointers the line stored and records
the blocks in the heap ledger, which owns sizes, sites and counters.

``realloc`` counts as one free plus one allocation: the old block is released and
the returned address starts a fresh lifecycle (also when it did not move). A
``realloc`` whose old pointer cannot be captured, or whose result is not observed,
makes the ledger inexact: a block may have been freed out of sight.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from tracelab.analysis.c_lexicon import INT_LITERAL_RE
from tracelab.analysis.context import StopContext
from tracelab.analysis.memory_access import Allocation
from tracelab.contracts.snapshot import AllocationSite
from tracelab.gdb.frames import FrameSnapshot, FrameVar
from tracelab.gdb.mi_values import parse_scalar
from tracelab.heap.address_space import extract_hex_address, is_valid_heap_or_data_address
from tracelab.inspect.classifier import display_name
from tracelab.inspect.context import Inspectors

_NULL_HEX_RE = re.compile(r"(?<![0-9a-fx])0x0+\b")


@dataclass(frozen=True, slots=True)
class _PendingAllocation:
    call_stack: tuple[str, ...]
    lvalue: str
    size: int | None
    kind: str
    line: int
    function: str
    old_address: str | None = None
    """``realloc``'s old pointer as captured before the step (``None``: null or unknown)."""


class AllocationTracker:
    def __init__(self, ins: Inspectors) -> None:
        self.ins = ins
        self._pending: list[_PendingAllocation] = []

    # ------------------------------------------------------------------ before the step
    def capture(
        self, frame: FrameSnapshot, ctx: StopContext, allocations: Sequence[Allocation]
    ) -> None:
        """Sizes and realloc old pointers of ``ctx.line``'s allocations, in one batch."""
        self._pending = []
        if not allocations:
            return
        exprs: list[str] = []
        for alloc in allocations:
            for expr in (alloc.size_expr, alloc.source):
                if expr and not INT_LITERAL_RE.match(expr) and expr not in exprs:
                    exprs.append(expr)
        values = self.ins.evaluator.evaluate_many(exprs) if exprs else {}
        for alloc in allocations:
            size = _size_of(alloc, values)
            old: str | None = None
            if alloc.kind == "realloc":
                old, reason = self._old_pointer(alloc, values)
                if reason is not None:
                    self.ins.heap.mark_inexact(f"{reason} at line {ctx.line}")
            if size is None and old is None and alloc.kind != "realloc":
                continue
            self._pending.append(
                _PendingAllocation(
                    frame.call_stack, alloc.lvalue, size, alloc.kind, ctx.line, ctx.func, old
                )
            )

    @staticmethod
    def _old_pointer(
        alloc: Allocation, values: Mapping[str, str | None]
    ) -> tuple[str | None, str | None]:
        """``(old address, reason it is unknown)``; a null pointer is a known, empty case."""
        if alloc.source is None:
            return None, "realloc old pointer is not side-effect-free"
        raw = values.get(alloc.source)
        if raw is None:
            return None, "realloc old pointer could not be evaluated"
        address = extract_hex_address(raw)
        if address is not None:
            return address, None
        text = raw.strip().lower()
        if text in {"0", "(nil)"} or _NULL_HEX_RE.search(text):
            return None, None  # a null old pointer: realloc behaves like malloc
        return None, "realloc old pointer could not be evaluated"

    # ------------------------------------------------------------------ at the next stop
    def resolve(self, frame: FrameSnapshot, step: int) -> None:
        """Record the blocks the allocations of the line just executed returned.

        Must run before the frame is classified: the ledger replaces a released
        address handed out again, so the new block is not drawn as freed.
        """
        pending, self._pending = self._pending, []
        try:
            self._resolve(pending, frame, step)
        except Exception:
            # A realloc whose result was never read may have released its old block.
            if any(p.kind == "realloc" for p in pending):
                self.ins.heap.mark_inexact("realloc result could not be resolved")
            raise

    def _resolve(self, pending: list[_PendingAllocation], frame: FrameSnapshot, step: int) -> None:
        live = [p for p in pending if p.call_stack == frame.call_stack]
        for dropped in pending:
            if dropped.kind == "realloc" and dropped not in live:
                self.ins.heap.mark_inexact(f"realloc result not observed at line {dropped.line}")
        if not live:
            return
        leaf = {display_name(v.name): v for v in frame.variables if v.frame_level == 0}
        values = known_values(self.ins, [p.lvalue for p in live], leaf)
        heap = self.ins.heap
        for alloc in live:
            address = extract_hex_address(values.get(alloc.lvalue))
            if address is None or not is_valid_heap_or_data_address(address):
                continue  # NULL: the allocation failed and the old block is untouched
            if alloc.kind == "realloc":
                if alloc.old_address is not None and is_valid_heap_or_data_address(
                    alloc.old_address
                ):
                    heap.release_by_realloc(alloc.old_address, step)
                    self.ins.bounds.forget(alloc.old_address)
                if alloc.size is None:
                    heap.mark_inexact(f"realloc size not captured at line {alloc.line}")
                    continue
            if alloc.size is None or alloc.size <= 0:
                continue
            self.ins.bounds.forget(address)
            site = AllocationSite(
                line=alloc.line, function=alloc.function, size=alloc.size, step=step
            )
            heap.record_allocation(address, alloc.size, site)


def _size_of(alloc: Allocation, values: Mapping[str, str | None]) -> int | None:
    if not alloc.size_expr:
        return None
    size: int | None
    if INT_LITERAL_RE.match(alloc.size_expr):
        size = int(alloc.size_expr)
    else:
        parsed = parse_scalar(values.get(alloc.size_expr) or "")
        size = parsed if isinstance(parsed, int) and not isinstance(parsed, bool) else None
    return size if size is not None and size > 0 else None


def known_values(
    ins: Inspectors, exprs: Sequence[str], leaf: Mapping[str, FrameVar]
) -> dict[str, str | None]:
    """Values of ``exprs``: from the frame's variables when collected, else from GDB."""
    values: dict[str, str | None] = {}
    missing: list[str] = []
    for expr in exprs:
        var = leaf.get(expr)
        if var is not None and var.value is not None:
            values[expr] = var.value
        else:
            missing.append(expr)
    if missing:
        values.update(ins.evaluator.evaluate_many(missing))
    return values
