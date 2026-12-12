"""Parsers for Valgrind's plain-text outputs.

:func:`parse_text_summary` reads the classic ``HEAP SUMMARY`` / ``LEAK SUMMARY`` blocks
of a human-readable Memcheck log. (In XML mode Valgrind suppresses that text summary;
the exact totals come from the xtree memory report, see
:mod:`tracelab.valgrind.xtree_memory`.)
"""

from __future__ import annotations

import re

from tracelab.contracts.audit import HeapSummary, LeakSummary
from tracelab.valgrind.xml_parser import parse_int

PID_PREFIX_RE = re.compile(r"^(?:==\d+==|--\d+--)\s?", re.MULTILINE)
"""``==pid==`` heads tool output, ``--pid--`` Valgrind's own warnings."""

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


def strip_pid_prefixes(log: str) -> str:
    return PID_PREFIX_RE.sub("", log).strip()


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
