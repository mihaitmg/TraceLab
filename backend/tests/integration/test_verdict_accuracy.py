"""Verdicts on C shapes that are easy to misread, traced through a real gcc and GDB."""

from __future__ import annotations

import pytest

from tracelab.config import Settings

from .heap_trace import HeapTrace, heap_trace

pytestmark = pytest.mark.integration


def _found(run: HeapTrace, kind: str) -> set[tuple[int, str, int | None, int | None]]:
    return {(w.line, w.expression, w.index, w.length) for w in run.warnings(kind)}


def test_pointers_to_arrays_are_judged_by_row_and_column(settings: Settings) -> None:
    run = heap_trace("pointer_to_array.c", settings)
    assert _found(run, "out_of_bounds") == {
        (run.line("seen += m[0][5];"), "m[0][5]", 5, 4),
        (run.line("mat[0][6] = 2;"), "mat[0][6]", 6, 4),
        (run.line("mat[8][0] = 3;"), "mat[8]", 8, 8),
    }
    assert [(w.line, w.expression) for w in run.warnings("use_after_free")] == [
        (run.line("total += mat[1][1];"), "mat[1]")
    ]
    after_free = next(s for s in run.snapshots if s.line == run.line("total += mat[1][1];"))
    assert after_free.stack_frames.hazards["mat"].kind == "dangling"


def test_allocations_smaller_than_one_element_are_out_of_bounds(settings: Settings) -> None:
    """A struct's first members may still fit, and a trailing array has no proven length."""
    run = heap_trace("short_allocations.c", settings)
    assert _found(run, "out_of_bounds") == {
        (run.line("three[0] = 1;"), "three[0]", 0, 0),
        (run.line("none[0] = 2;"), "none[0]", 0, 0),
    }


@pytest.mark.parametrize("stdin", ["sort", "tree"])
def test_a_block_kept_by_a_library_callback_never_leaks(settings: Settings, stdin: str) -> None:
    run = heap_trace("library_callbacks.c", settings, stdin=stdin)
    assert run.leaks == []
    assert "inconclusive" in run.verdicts()


def test_blocks_stored_through_unnamed_lvalues_never_leak(settings: Settings) -> None:
    run = heap_trace("hidden_heap_writes.c", settings)
    assert run.leaks == []
    assert run.exit_report().lost_blocks == 0
