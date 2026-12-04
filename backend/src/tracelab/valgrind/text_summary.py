"""Parsers for Valgrind's plain-text outputs.

* :func:`parse_xtree_totals` reads the ``totals:`` line of an xtree memory report
  (callgrind format). In XML mode Valgrind suppresses its text ``HEAP SUMMARY``,
  but the same process can still write this report, which carries the exact
  allocation totals; that is what keeps the audit to a single Valgrind run.
* :func:`parse_text_summary` reads the classic ``HEAP SUMMARY`` / ``LEAK SUMMARY``
  blocks of a human-readable Memcheck log.
"""

from __future__ import annotations

import re

from tracelab.contracts.audit import HeapSummary, LeakSummary
from tracelab.valgrind.xml_parser import parse_int

PID_PREFIX_RE = re.compile(r"^==\d+==\s?", re.MULTILINE)

_NUM = r"([\d,]+)"
_IN_USE_RE = re.compile(rf"in use at exit:\s*{_NUM}\s*bytes\s+in\s+{_NUM}\s*blocks", re.I)
_USAGE_RE = re.compile(
    rf"total heap usage:\s*{_NUM}\s*allocs,\s*{_NUM}\s*frees,\s*{_NUM}\s*bytes allocated", re.I
)
_LEAK_LINE_RE = {
    key: re.compile(rf"{label}:\s*{_NUM}\s*bytes\s+in\s+{_NUM}\s*blocks", re.I)
    for key, label in (
        ("definitely_lost", "definitely lost"),
        ("indirectly_lost", "indirectly lost"),
        ("possibly_lost", "possibly lost"),
        ("still_reachable", "still reachable"),
        ("suppressed", "suppressed"),
    )
}

# xtree event names -> HeapSummary fields
_XTREE_EVENTS = {
    "curB": "in_use_at_exit_bytes",
    "curBk": "in_use_at_exit_blocks",
    "totB": "total_bytes_allocated",
    "totBk": "total_allocs",
    "totFdBk": "total_frees",
}


def strip_pid_prefixes(log: str) -> str:
    return PID_PREFIX_RE.sub("", log).strip()


def parse_xtree_totals(report: str) -> HeapSummary | None:
    """Heap totals from an xtree memory report, or ``None`` if it is missing/partial.

    Columns are matched by the ``events:`` header, not by position.
    """
    events: list[str] = []
    totals: list[str] | None = None
    for line in report.splitlines():
        if line.startswith("events:"):
            events = line.split(":", 1)[1].split()
        elif line.startswith("totals:"):
            totals = line.split(":", 1)[1].split()
    if totals is None or not events or len(totals) != len(events):
        return None
    by_event = dict(zip(events, totals, strict=True))
    if not all(name in by_event for name in _XTREE_EVENTS):
        return None
    return HeapSummary(**{fld: parse_int(by_event[name]) for name, fld in _XTREE_EVENTS.items()})


def parse_text_summary(log: str) -> tuple[HeapSummary | None, LeakSummary | None]:
    """Heap and leak summaries from a classic Memcheck text log (``None`` when absent)."""
    heap: HeapSummary | None = None
    in_use = _IN_USE_RE.search(log)
    usage = _USAGE_RE.search(log)
    if in_use or usage:
        heap = HeapSummary(
            in_use_at_exit_bytes=parse_int(in_use.group(1)) if in_use else 0,
            in_use_at_exit_blocks=parse_int(in_use.group(2)) if in_use else 0,
            total_allocs=parse_int(usage.group(1)) if usage else 0,
            total_frees=parse_int(usage.group(2)) if usage else 0,
            total_bytes_allocated=parse_int(usage.group(3)) if usage else 0,
        )

    values: dict[str, int] = {}
    for key, pattern in _LEAK_LINE_RE.items():
        match = pattern.search(log)
        if match:
            values[f"{key}_bytes"] = parse_int(match.group(1))
            values[f"{key}_blocks"] = parse_int(match.group(2))
    return heap, (LeakSummary(**values) if values else None)
