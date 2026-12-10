"""Render a Valgrind-style human-readable Memcheck report from parsed results.

A single XML-mode run leaves Valgrind's own text log empty, so the report shown
in the audit view is rebuilt here in the familiar text layout. It round-trips
through :func:`tracelab.valgrind.text_summary.parse_text_summary`.
"""

from __future__ import annotations

from collections.abc import Iterable

from tracelab.contracts.audit import HeapSummary, LeakSummary, ValgrindDiagnostic, ValgrindFrame


def _frame(frame: ValgrindFrame, first: bool) -> str:
    where = f"{frame.file}:{frame.line}" if frame.file and frame.line else frame.file or "???"
    return f"   {'at' if first else 'by'} {frame.ip or '0x?'}: {frame.fn} ({where})"


def _diagnostic(diag: ValgrindDiagnostic) -> list[str]:
    lines = [diag.what]
    lines.extend(_frame(frame, i == 0) for i, frame in enumerate(diag.stack))
    for aux in diag.aux:
        lines.append(f" {aux.text}")
        lines.extend(_frame(frame, i == 0) for i, frame in enumerate(aux.stack))
    return lines


def _blocks(nbytes: int, nblocks: int) -> str:
    return f"{nbytes:,} bytes in {nblocks:,} blocks"


def render_report(
    diagnostics: Iterable[ValgrindDiagnostic],
    heap: HeapSummary,
    leaks: LeakSummary,
    *,
    preamble: str = "",
) -> str:
    diags = list(diagnostics)
    errors = [d for d in diags if not d.is_leak]
    leak_records = [d for d in diags if d.is_leak]

    lines: list[str] = []
    if preamble.strip():
        lines += [preamble.strip(), ""]
    for diag in errors:
        lines += [*_diagnostic(diag), ""]

    lines += [
        "HEAP SUMMARY:",
        f"    in use at exit: {_blocks(heap.in_use_at_exit_bytes, heap.in_use_at_exit_blocks)}",
        f"  total heap usage: {heap.total_allocs:,} allocs, {heap.total_frees:,} frees, "
        f"{heap.total_bytes_allocated:,} bytes allocated",
        "",
    ]
    for diag in leak_records:
        lines += [*_diagnostic(diag), ""]

    if leak_records or heap.in_use_at_exit_bytes:
        categories = (
            ("definitely lost", leaks.definitely_lost_bytes, leaks.definitely_lost_blocks),
            ("indirectly lost", leaks.indirectly_lost_bytes, leaks.indirectly_lost_blocks),
            ("possibly lost", leaks.possibly_lost_bytes, leaks.possibly_lost_blocks),
            ("still reachable", leaks.still_reachable_bytes, leaks.still_reachable_blocks),
            ("suppressed", leaks.suppressed_bytes, leaks.suppressed_blocks),
        )
        lines.append("LEAK SUMMARY:")
        lines += [f"{label:>18}: {_blocks(b, n)}" for label, b, n in categories]
        lines.append("")
    else:
        lines += ["All heap blocks were freed -- no leaks are possible", ""]

    occurrences = sum(d.occurrences for d in errors)
    lines.append(f"ERROR SUMMARY: {occurrences} errors from {len(errors)} contexts")
    return "\n".join(lines)
