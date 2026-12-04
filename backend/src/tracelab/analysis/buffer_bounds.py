"""Infer how many elements a ``T *`` heap buffer holds.

DWARF only knows ``int *``; the element count lives in the program logic. The
inference tries, in order: an address already validated this session; the
identifier used in the buffer's ``malloc``/``calloc``/``realloc`` size (or in a
``< n`` / ``n - 1`` bound when the buffer is subscripted) found among the owning
struct's scalar fields; the smallest non-cursor sibling scalar; the same bound
identifiers among frame locals; and finally ``cursor + 1``.

Separately, the byte size of every allocation whose size expression could be
evaluated just before it ran is kept as a *proven* extent. Inferred lengths are
good enough to draw a buffer; only a proven extent may declare an access out of
bounds.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from tracelab.analysis.c_lexicon import (
    BOUND_LT_RE,
    C_SYNTAX_KEYWORDS,
    MINUS_ONE_RE,
    extract_ordered_identifiers,
)
from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.context import StopContext
from tracelab.analysis.index_cursors import IndexCursorAnalyzer

PLAUSIBLE_LENGTH_MAX = 4096


class BufferBoundsInferer:
    def __init__(
        self,
        source: CSourceIndex,
        cursors: IndexCursorAnalyzer,
        *,
        max_struct_buffer_elements: int,
        max_array_elements: int,
    ) -> None:
        self.source = source
        self.cursors = cursors
        self.max_struct_buffer = max_struct_buffer_elements
        self.max_array = max_array_elements
        self._ledger: dict[str, int] = {}
        self._extents: dict[str, int] = {}
        self._bound_candidates: dict[str, list[str]] = {}
        self._alloc_candidates: dict[str, list[str]] = {}

    def remember(self, address: str, length: int) -> None:
        """Record a length proven elsewhere (a fixed array's DWARF bound) for its address."""
        if 1 <= length <= PLAUSIBLE_LENGTH_MAX:
            self._ledger[address] = length

    def known_length(self, address: str) -> int | None:
        return self._ledger.get(address)

    def record_allocation(self, address: str, size_bytes: int) -> None:
        """The byte size an allocator just returned ``address`` for (a fresh lifecycle)."""
        self._ledger.pop(address, None)
        if size_bytes > 0:
            self._extents[address] = size_bytes
        else:
            self._extents.pop(address, None)

    def allocation_size(self, address: str) -> int | None:
        """Proven byte size of the block allocated at ``address``, if it was captured."""
        return self._extents.get(address)

    def forget(self, address: str) -> None:
        """Drop a validated length when its block is freed (addresses get reused)."""
        self._ledger.pop(address, None)
        self._extents.pop(address, None)

    def alloc_candidates(self, ptr_leaf: str) -> list[str]:
        """Identifiers in the size of an allocation stored into ``ptr_leaf``."""
        cached = self._alloc_candidates.get(ptr_leaf)
        if cached is None:
            alloc_re = re.compile(
                rf"\b{re.escape(ptr_leaf)}\s*(?:\[[^\]]+\])?\s*=\s*(?:\([^\)]*\)\s*)?"
                rf"(?:malloc|calloc|realloc)\s*\(\s*([^,\)\*]+)"
            )
            cached = []
            for match in alloc_re.finditer(self.source.code_text):
                for ident in extract_ordered_identifiers(match.group(1)):
                    if ident not in C_SYNTAX_KEYWORDS and ident not in cached:
                        cached.append(ident)
            self._alloc_candidates[ptr_leaf] = cached
        return cached

    def bound_candidates(self, ptr_leaf: str) -> list[str]:
        """Allocation-size identifiers first, then ``< n`` / ``n - 1`` loop bounds."""
        cached = self._bound_candidates.get(ptr_leaf)
        if cached is not None:
            return cached
        src = self.source.code_text
        found = list(self.alloc_candidates(ptr_leaf))
        if re.search(rf"\b{re.escape(ptr_leaf)}\s*\[", src):
            for pattern in (BOUND_LT_RE, MINUS_ONE_RE):
                for match in pattern.finditer(src):
                    ident = match.group(1)
                    if ident not in C_SYNTAX_KEYWORDS and ident not in found:
                        found.append(ident)
        self._bound_candidates[ptr_leaf] = found
        return found

    def infer(
        self,
        ctx: StopContext,
        ptr_leaf: str,
        sister_scalars: Mapping[str, int],
        frame_scalars: Mapping[str, int],
        address: str | None = None,
    ) -> int | None:
        if address and address in self._ledger:
            return self._ledger[address]

        def remember(length: int) -> int:
            if address:
                self._ledger[address] = length
            return length

        candidates = self.bound_candidates(ptr_leaf)
        field_cursors = self.cursors.field_subscript_cursors(ptr_leaf)
        # An identifier sizing this pointer's own allocation is its length even when it
        # also appears in a subscript (``m[rows - 1]``); loop bounds must not be cursors.
        alloc = set(self.alloc_candidates(ptr_leaf))

        for cand in candidates:
            value = sister_scalars.get(cand)
            if (
                value is not None
                and (cand in alloc or cand not in field_cursors)
                and 1 <= value <= PLAUSIBLE_LENGTH_MAX
            ):
                return remember(min(value, self.max_struct_buffer))

        siblings = [
            v
            for k, v in sister_scalars.items()
            if k not in field_cursors and 1 <= v <= PLAUSIBLE_LENGTH_MAX
        ]
        if siblings:
            return remember(min(*siblings, self.max_struct_buffer))

        local_cursors = self.cursors.proven_indices(ctx.func, ptr_leaf, ctx.line)
        for cand in candidates:
            value = frame_scalars.get(cand)
            usable = cand in alloc or cand not in local_cursors
            if value is not None and usable and 1 <= value <= self.max_array:
                return remember(value)

        for k, v in sister_scalars.items():
            if k in field_cursors and 0 <= v < self.max_struct_buffer:
                return v + 1
        return None
