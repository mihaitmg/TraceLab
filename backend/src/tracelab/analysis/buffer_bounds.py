"""Infer how many elements a ``T *`` heap buffer holds.

DWARF only knows ``int *``; the element count lives in the program logic. A block the
heap ledger tracks is sized from its proven extent first
(:class:`~tracelab.inspect.heap_buffers.HeapBufferSizer`); this inference is the
fallback. It tries, in order: an address already validated this session; the
identifier used in the buffer's ``malloc``/``calloc``/``realloc`` size (or in a
``< n`` / ``n - 1`` bound when the buffer is subscripted) found among the owning
struct's scalar fields; the smallest non-cursor sibling scalar; the same bound
identifiers among frame locals; and finally ``cursor + 1``.

Inferred lengths are good enough to draw a buffer; only a size proven by the heap
ledger (:meth:`~tracelab.heap.lifecycle.HeapLedger.proven_size`) or a DWARF array
bound may declare an access out of bounds.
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

_SIZEOF_RE = re.compile(r"\bsizeof\b\s*")
_UNARY_OPERAND_RE = re.compile(r"[\s*&]*[A-Za-z_]\w*(?:\s*(?:->|\.)\s*[A-Za-z_]\w*|\s*\[[^\]]*\])*")


def _matching_paren(text: str, open_at: int) -> int:
    """Index just past the ``)`` closing the ``(`` at ``open_at`` (``len(text)`` if none)."""
    depth = 0
    for pos in range(open_at, len(text)):
        if text[pos] == "(":
            depth += 1
        elif text[pos] == ")":
            depth -= 1
            if depth == 0:
                return pos + 1
    return len(text)


def strip_sizeof_terms(expr: str) -> str:
    """``expr`` without its ``sizeof`` terms: an element size, never a count.

    ``sizeof(T)`` loses its whole parenthesised operand, however deeply nested
    (``sizeof(((struct S *)0)->f)``); ``sizeof *p`` / ``sizeof p->f[0]`` lose their
    unary operand.
    """
    out: list[str] = []
    pos = 0
    while (match := _SIZEOF_RE.search(expr, pos)) is not None:
        out.append(expr[pos : match.start()])
        operand = match.end()
        if operand < len(expr) and expr[operand] == "(":
            pos = _matching_paren(expr, operand)
        else:
            unary = _UNARY_OPERAND_RE.match(expr, operand)
            pos = unary.end() if unary else operand
        out.append(" ")
    out.append(expr[pos:])
    return "".join(out)


def _call_arguments(text: str, start: int) -> list[str] | None:
    """Top-level arguments of the call whose ``(`` ends right before ``start``."""
    depth = 0
    args: list[str] = []
    begin = start
    for pos in range(start, len(text)):
        char = text[pos]
        if char in "([":
            depth += 1
        elif char in ")]":
            if depth == 0:
                args.append(text[begin:pos])
                return args
            depth -= 1
        elif char == "," and depth == 0:
            args.append(text[begin:pos])
            begin = pos + 1
    return None


def allocation_size_identifiers(code: str, ptr_leaf: str, *, rows: bool = False) -> list[str]:
    """Identifiers counting the elements of allocations stored into ``ptr_leaf``.

    Every argument of ``malloc`` / ``calloc`` / ``realloc`` (``realloc``'s old pointer
    excepted) is read in full, with ``sizeof`` terms dropped: ``sizeof(int) * n``,
    ``sizeof *v * n`` and ``n * sizeof(int)`` all name ``n``. With ``rows``, only
    allocations stored into a subscript (``m[i] = malloc(...)``) count.
    """
    subscript = r"\s*\[[^\]]+\]" if rows else r"\s*(?:\[[^\]]+\])?"
    call_re = re.compile(
        rf"\b{re.escape(ptr_leaf)}{subscript}\s*=\s*(?:\([^\)]*\)\s*)?"
        rf"(malloc|calloc|realloc)\s*\("
    )
    found: list[str] = []
    for match in call_re.finditer(code):
        args = _call_arguments(code, match.end())
        if args is None:
            continue
        if match.group(1) == "realloc":
            args = args[1:]
        for arg in args:
            for ident in extract_ordered_identifiers(strip_sizeof_terms(arg)):
                if ident not in C_SYNTAX_KEYWORDS and ident not in found:
                    found.append(ident)
    return found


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
        self._bound_candidates: dict[str, list[str]] = {}
        self._alloc_candidates: dict[str, list[str]] = {}
        self._subscripted: dict[str, bool] = {}

    def remember(self, address: str, length: int) -> None:
        """Record a length proven elsewhere (a fixed array's DWARF bound) for its address."""
        if 1 <= length <= PLAUSIBLE_LENGTH_MAX:
            self._ledger[address] = length

    def known_length(self, address: str) -> int | None:
        return self._ledger.get(address)

    def forget(self, address: str) -> None:
        """Drop a validated length when its block is freed (addresses get reused)."""
        self._ledger.pop(address, None)

    def alloc_candidates(self, ptr_leaf: str) -> list[str]:
        """Identifiers in the size of an allocation stored into ``ptr_leaf``."""
        cached = self._alloc_candidates.get(ptr_leaf)
        if cached is None:
            cached = allocation_size_identifiers(self.source.code_text, ptr_leaf)
            self._alloc_candidates[ptr_leaf] = cached
        return cached

    def is_subscripted(self, ptr_leaf: str) -> bool:
        """``ptr_leaf[...]`` appears in the program: it is used as an array."""
        cached = self._subscripted.get(ptr_leaf)
        if cached is None:
            cached = bool(re.search(rf"\b{re.escape(ptr_leaf)}\s*\[", self.source.code_text))
            self._subscripted[ptr_leaf] = cached
        return cached

    def bound_candidates(self, ptr_leaf: str) -> list[str]:
        """Allocation-size identifiers first, then ``< n`` / ``n - 1`` loop bounds."""
        cached = self._bound_candidates.get(ptr_leaf)
        if cached is not None:
            return cached
        src = self.source.code_text
        found = list(self.alloc_candidates(ptr_leaf))
        if self.is_subscripted(ptr_leaf):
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
