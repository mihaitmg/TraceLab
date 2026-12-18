"""Reduce an xtree memory report (Callgrind format) to heap totals and per-line sites.

A **site** is a user-source line whose heap cost was charged there:

* a call from a user line into code outside the user's file (``printf`` allocating
  its stream buffer, ``strdup``, ...), or
* a user line's own cost: Valgrind hides the allocator it replaces (``malloc``,
  ``free``, ...), so ``p = malloc(n)`` shows as a cost of the line itself. Its callee
  names are the allocator calls the code on that line makes (comments and literals
  aside) when the source is given.

Calls between user functions are not sites: their cost is charged where the callee
reaches the allocator.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from tracelab.analysis.c_lexicon import strip_comments_and_literals
from tracelab.analysis.c_source import source_lines, unix_newlines
from tracelab.contracts.audit import HeapSiteCost, HeapSummary
from tracelab.valgrind.callgrind import parse_callgrind
from tracelab.valgrind.xml_parser import is_user_file

TOTAL_FIELDS = {
    "curB": "in_use_at_exit_bytes",
    "curBk": "in_use_at_exit_blocks",
    "totB": "total_bytes_allocated",
    "totBk": "total_allocs",
    "totFdBk": "total_frees",
}
"""xtree event name -> :class:`HeapSummary` field."""
SITE_FIELDS = {
    "curB": "cur_bytes",
    "curBk": "cur_blocks",
    "totB": "total_bytes",
    "totBk": "total_blocks",
    "totFdB": "freed_bytes",
    "totFdBk": "freed_blocks",
}
"""xtree event name -> :class:`HeapSiteCost` field."""

REPLACED_ALLOCATORS = (
    "malloc",
    "calloc",
    "realloc",
    "reallocarray",
    "free",
    "memalign",
    "posix_memalign",
    "aligned_alloc",
    "valloc",
    "pvalloc",
)
"""The libc heap functions Memcheck replaces, hence hides from xtree stacks."""
_ALLOCATOR_CALL_RE = re.compile(rf"(?<!\.)(?<!->)\b({'|'.join(REPLACED_ALLOCATORS)})\s*\(")
"""A call to a libc allocator by name; ``ops->free(q)`` and ``pool.free(q)`` call members."""
_NULL_TOTALS_RE = re.compile(r"^totals:\s*\(null\)\s*$", re.MULTILINE)
"""Valgrind's whole ``totals:`` line for a program that never allocated."""


@dataclass(frozen=True, slots=True)
class XtreeMemory:
    totals: HeapSummary | None
    sites: list[HeapSiteCost]


@dataclass(slots=True)
class _Site:
    function: str
    costs: dict[str, int]
    callees: set[str]


def _totals(events: tuple[str, ...], totals: tuple[int, ...] | None) -> HeapSummary | None:
    if totals is None or not events or len(totals) != len(events):
        return None
    by_event = dict(zip(events, totals, strict=True))
    if not all(name in by_event for name in TOTAL_FIELDS):
        return None
    return HeapSummary(**{fld: by_event[name] for name, fld in TOTAL_FIELDS.items()})


def parse_xtree_memory(text: str, source_name: str, *, source: str = "") -> XtreeMemory:
    """Heap totals and the per-line sites of an xtree memory report.

    ``source`` is the user's C text; it names the hidden allocator on lines whose cost
    is their own.
    """
    profile = parse_callgrind(text)
    lines = source_lines(strip_comments_and_literals(unix_newlines(source)))
    fields = [SITE_FIELDS.get(event) for event in profile.events]
    sites: dict[int, _Site] = {}

    def charge(line: int, function: str, costs: tuple[int, ...], callees: set[str]) -> None:
        if line <= 0 or not any(costs):
            return
        empty = dict.fromkeys(SITE_FIELDS.values(), 0)
        site = sites.setdefault(line, _Site(function, empty, set()))
        for fld, cost in zip(fields, costs, strict=False):
            if fld is not None:
                site.costs[fld] += cost
        site.callees |= callees

    for call in profile.calls:
        if is_user_file(call.file, source_name) and not is_user_file(call.callee_file, source_name):
            charge(call.line, call.function, call.costs, {call.callee} if call.callee else set())
    for own in profile.self_costs:
        if is_user_file(own.file, source_name):
            text_line = lines[own.line - 1] if 0 < own.line <= len(lines) else ""
            charge(own.line, own.function, own.costs, set(_ALLOCATOR_CALL_RE.findall(text_line)))

    result = [
        HeapSiteCost(
            file=source_name,
            line=line,
            function=site.function,
            callees=sorted(site.callees),
            **site.costs,
        )
        for line, site in sites.items()
    ]
    result.sort(key=lambda s: (-s.total_bytes, -s.freed_bytes, s.file, s.line))
    totals = _totals(profile.events, profile.totals)
    no_records = not profile.self_costs and not profile.calls
    if totals is None and no_records and _NULL_TOTALS_RE.search(text):
        totals = HeapSummary()
    return XtreeMemory(totals=totals, sites=result)
