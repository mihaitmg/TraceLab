"""Exact runtime allocation tracking: values in flight, library retention, journal loss."""

from __future__ import annotations

import pytest

from tracelab.config import Settings

from .heap_trace import heap_trace

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("no_leftovers")]


# --------------------------------------------------------------------------- in flight
def test_block_allocated_and_retained_on_one_line_never_leaks(settings: Settings) -> None:
    """``s = strdup(...); putenv(s);``: ``s`` only holds the block once the line ran."""
    run = heap_trace("journal_retain_same_line.c", settings)
    assert run.completed.exit_code == 0
    assert run.leaks == []
    assert run.verdicts() == {"complete"}
    assert run.exit_report().lost_blocks == 0


def test_one_line_loop_handing_blocks_to_a_library_never_leaks(settings: Settings) -> None:
    run = heap_trace("journal_retain_loop_line.c", settings)
    assert run.completed.exit_code == 0
    assert run.leaks == []
    assert run.warnings("out_of_bounds") == []
    assert run.completed.heap_exit is None or run.completed.heap_exit.lost_blocks == 0


def test_return_split_over_lines_keeps_its_block_in_flight(settings: Settings) -> None:
    run = heap_trace("journal_split_return.c", settings)
    assert run.completed.exit_code == 0
    assert run.leaks == []
    assert run.verdicts() == {"complete"}
    assert run.exit_report().lost_blocks == 0


def test_values_returned_mid_line_stay_roots_until_the_line_ends(settings: Settings) -> None:
    """``both(make("first"), make("second"))``: while the second ``make`` runs, the first
    block sits in ``main``'s temporaries only."""
    run = heap_trace("journal_inflight_args.c", settings)
    assert run.completed.exit_code == 0
    assert run.leaks == []
    assert run.verdicts() == {"complete"}
    last = run.heap(run.snapshots[-1])
    assert (last.total_allocs, last.total_frees, last.live_bytes) == (4, 4, 0)


def test_block_a_user_function_returns_into_a_library_is_pinned(settings: Settings) -> None:
    run = heap_trace("journal_retain_returned.c", settings)
    assert run.completed.exit_code == 0
    assert run.leaks == []
    # Inside ``pick`` the caller's array is not listed: those stops stay inconclusive.
    assert run.verdicts() <= {"complete", "inconclusive"}
    drop = run.line("values[0] = NULL;")
    after = next(i for i, s in enumerate(run.snapshots) if s.line == drop) + 1
    assert run.heap(run.snapshots[after]).leak_check == "complete"
    report = run.exit_report()
    assert (report.lost_blocks, report.still_reachable_blocks) == (0, 1)


# --------------------------------------------------------------------------- unseen releases
def test_argz_reallocation_turns_the_ledger_inexact(settings: Settings) -> None:
    """``argz_add(&argz, ...)`` may move the tracked vector inside libc: no verdict after."""
    run = heap_trace("journal_argz.c", settings)
    assert run.completed.exit_code == 0
    assert run.leaks == []
    call = run.line("argz_add(&argz, &len,")
    first = next(i for i, s in enumerate(run.snapshots) if s.line == call)
    assert {run.heap(s).leak_check for s in run.snapshots[first + 1 :]} == {"untracked"}
    assert run.completed.heap_exit is None


def test_lost_journal_events_drop_every_proven_size(settings: Settings) -> None:
    """The one-line loop overflows a 64-record journal; ``b`` then reuses ``a``'s address.
    No out-of-bounds verdict may come from ``a``'s stale 16-byte size."""
    tiny = settings.model_copy(update={"alloc_journal_capacity": 64})
    run = heap_trace("journal_overflow_oob.c", tiny)
    assert run.completed.exit_code == 0
    assert run.warnings("out_of_bounds") == []
    assert run.heap(run.snapshots[-1]).leak_check == "untracked"


# --------------------------------------------------------------------------- verdicts kept
def test_over_mode_helpers_passing_scalars_keep_leak_checks_on(settings: Settings) -> None:
    run = heap_trace("journal_over_scalar_helpers.c", settings, mode="over")
    assert run.completed.exit_code == 0
    (leak,) = run.leaks
    assert leak.line == run.line("leak = NULL;")
    assert run.verdicts() == {"complete"}
    assert run.exit_report().lost_blocks == 1


def test_function_like_macros_pin_nothing(settings: Settings) -> None:
    run = heap_trace("journal_macro_calls.c", settings)
    assert run.completed.exit_code == 0
    (leak,) = run.leaks
    assert leak.line == run.line("root->l = NULL;")
    assert leak.leak_kind == "definite"
    assert run.exit_report().lost_blocks == 1


def test_one_line_loop_index_is_never_judged_before_it_is_set(settings: Settings) -> None:
    run = heap_trace("journal_one_line_loop_index.c", settings)
    assert run.completed.exit_code == 0
    assert run.warnings("out_of_bounds") == []
