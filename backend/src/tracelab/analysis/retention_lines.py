"""Lines that may hand heap memory to a library, or start a thread, out of sight.

A recording window runs the program natively up to its start: no line is stepped, so
:class:`~tracelab.inspect.exactness_gate.ExactnessGate` never sees the lines it would
pin blocks on or hide roots for. :func:`retention_lines` lists a static superset of
those lines; the trace puts an ignore-count breakpoint on each one and, at the
window's opening, any of them that ran makes the leak verdicts inconclusive.
"""

from __future__ import annotations

from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.heap_effects import (
    THREAD_SPAWNING_CALLS,
    calls_through_expression,
    count_calls,
    released_through_address,
    retained_by_library,
    transparent_macros,
)


def retention_lines(source: CSourceIndex) -> frozenset[int]:
    """Every line whose statement starts a thread, calls through an expression, or hands
    a value to a library call outside ``NEVER_RETAINS`` (directly or by address).

    User functions are no library calls: the lines of their bodies are listed on their
    own, so a retaining call inside a helper or a callback is covered where it runs.
    """
    users = source.defined_functions
    skipped = users | transparent_macros(source.function_macros, users)
    spawners = THREAD_SPAWNING_CALLS - users
    lines: set[int] = set()
    for line in range(1, source.line_count + 1):
        if not source.clean_line(line).strip():
            continue
        statement = source.statement_text(line)
        if (
            retained_by_library(statement, skipped)
            or released_through_address(statement, skipped)
            or any(count_calls(statement, callee) for callee in spawners)
            or calls_through_expression(statement)
        ):
            lines.add(line)
    return frozenset(lines)
