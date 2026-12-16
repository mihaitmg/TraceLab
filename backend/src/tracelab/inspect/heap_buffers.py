"""Element counts of ``T *`` heap buffers, proven by the heap ledger.

The allocator journal records the byte size of every ``malloc`` / ``calloc`` /
``realloc`` (:meth:`~tracelab.heap.lifecycle.HeapLedger.extent`). Dividing what is
left of the block past the pointer by ``sizeof(T)`` gives the buffer's length
however the size was spelled (``sizeof(int) * n``, ``sizeof *v * CAP``, ``5 *
sizeof(long)``) and keeps following the block through ``realloc``. The syntactic
inference of :class:`~tracelab.analysis.buffer_bounds.BufferBoundsInferer` remains
the fallback for blocks the ledger does not size (allocated before a recording
window, or once the ledger is inexact).
"""

from __future__ import annotations

from typing import Protocol

from tracelab.analysis.buffer_bounds import BufferBoundsInferer
from tracelab.analysis.c_lexicon import CHARACTER_TYPES
from tracelab.dwarf.ptype_parser import strip_qualifiers
from tracelab.heap.lifecycle import HeapLedger


class SizeofEvaluator(Protocol):
    def evaluate_int(self, expr: str) -> int | None: ...


class HeapBufferSizer:
    def __init__(
        self, heap: HeapLedger, evaluator: SizeofEvaluator, bounds: BufferBoundsInferer
    ) -> None:
        self.heap = heap
        self.evaluator = evaluator
        self.bounds = bounds
        self._sizes: dict[str, int | None] = {}

    def element_size(self, elem_type: str) -> int | None:
        """``sizeof(elem_type)``, measured in the inferior once per type and session."""
        if elem_type not in self._sizes:
            size = self.evaluator.evaluate_int(f"sizeof({elem_type})")
            self._sizes[elem_type] = size if size is not None and size > 0 else None
        return self._sizes[elem_type]

    def length(self, address: str, elem_type: str, ptr_leaf: str) -> int | None:
        """Whole ``elem_type`` elements from ``address`` to the end of its block.

        ``0``: proven empty (the block is released, or holds less than one element):
        the pointer must not be drawn as an array. ``None``: the ledger proves nothing
        here and the caller falls back to syntactic inference. A character pointer the
        program never subscripts is a string (``strdup``), left to that fallback too.
        """
        if strip_qualifiers(elem_type) in CHARACTER_TYPES and not self.bounds.is_subscripted(
            ptr_leaf
        ):
            return None
        extent = self.heap.extent(address)
        if extent is None:
            return None
        if extent.released:
            return 0
        if extent.struct_type is not None:
            return None  # a member of a struct: its extent is not the block's
        size = self.element_size(elem_type)
        if size is None:
            return None
        return (extent.size - extent.offset) // size
