"""Exact runtime allocation tracking: values in flight, library retention, journal loss."""

from __future__ import annotations

from pathlib import Path

import pytest

from tracelab.config import Settings
from tracelab.trace.engine import TraceEngine

from .heap_trace import HeapTrace, heap_trace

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
    """With spilling disabled, the one-line loop overflows a 64-record journal; ``b`` then
    reuses ``a``'s address. No out-of-bounds verdict may come from ``a``'s stale size."""
    tiny = settings.model_copy(
        update={"alloc_journal_capacity": 64, "alloc_journal_spill_max_records": 0}
    )
    run = heap_trace("journal_overflow_oob.c", tiny)
    assert run.completed.exit_code == 0
    assert run.warnings("out_of_bounds") == []
    assert run.heap(run.snapshots[-1]).leak_check == "untracked"


def test_spilled_laps_keep_the_same_program_exact(settings: Settings) -> None:
    tiny = settings.model_copy(update={"alloc_journal_capacity": 64})
    run = heap_trace("journal_overflow_oob.c", tiny)
    assert run.completed.exit_code == 0
    assert run.warnings("out_of_bounds") == []
    assert run.heap(run.snapshots[-1]).leak_check == "complete"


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


# --------------------------------------------------------------------------- previously untracked
def test_runtime_sized_and_returned_blocks_are_tracked(settings: Settings) -> None:
    run = heap_trace("journal_runtime_sizes.c", settings)
    assert run.completed.exit_code == 0
    assert all(run.heap(s).untracked_blocks == 0 for s in run.snapshots)
    assert run.verdicts() == {"complete"}

    (leak,) = run.leaks
    assert (leak.line, leak.expression, leak.leak_kind) == (run.line("c = NULL;"), "c", "definite")
    assert leak.allocation is not None
    assert (leak.allocation.line, leak.allocation.size) == (run.line("char *c = malloc"), 8)

    returned = {
        n.allocation.line: n.allocation.size
        for s in run.snapshots
        for n in s.graph.nodes
        if n.allocation is not None and n.type == "struct Node"
    }
    assert returned == {run.line("return malloc(sizeof(struct Node));"): 16}

    after = next(s for s in run.snapshots if s.line == run.line('printf("%s %d\\n"'))
    stats = run.heap(after)
    assert (stats.total_allocs, stats.total_frees) == (3, 1)
    assert (stats.total_allocated_bytes, stats.total_freed_bytes) == (32, 8)


def test_realloc_lifecycle_is_exact(settings: Settings) -> None:
    run = heap_trace("journal_realloc.c", settings)
    assert run.completed.exit_code == 0
    assert "1\n" in run.stdout
    assert run.leaks == []
    assert run.verdicts() == {"complete"}

    moved = run.line("p = realloc(p, 4096);")
    at = next(i for i, s in enumerate(run.snapshots) if s.line == moved)
    after_move = run.snapshots[at + 1]
    old = after_move.stack_frames.locals["old"]
    (card,) = [n for n in after_move.graph.nodes if n.id == old]
    assert (card.status, card.freed_via) == ("freed", "realloc")

    # (allocs, frees, allocated bytes, freed bytes) after each realloc line.
    expected = {
        "p = realloc(p, 24);": (2, 1, 44, 20),  # in place: a free and an allocation
        "p = realloc(p, 4096);": (4, 2, 4160, 44),
        "struct Rec *q = realloc(p, huge);": (4, 2, 4160, 44),  # failed: nothing changed
        "p = realloc(q, 0);": (4, 3, 4160, 4140),
    }
    for text, totals in expected.items():
        i = next(i for i, s in enumerate(run.snapshots) if s.line == run.line(text))
        stats = run.heap(run.snapshots[i + 1])
        got = (
            stats.total_allocs,
            stats.total_frees,
            stats.total_allocated_bytes,
            stats.total_freed_bytes,
        )
        assert got == totals, text
    last = run.heap(run.snapshots[-1])
    assert (last.total_frees, last.live_bytes) == (4, 0)
    assert run.exit_report().lost_blocks == 0


def test_libc_owned_blocks_are_tracked_and_freed(settings: Settings) -> None:
    long_line = "x" * 200
    run = heap_trace("journal_libc_owned.c", settings, stdin=f"hi\n{long_line}\n")
    assert run.completed.exit_code == 0
    printed = [line.split() for line in run.stdout.splitlines()]
    sizes = {i: int(size) for i, (_, size) in enumerate(printed)}
    assert [name for name, _ in printed] == [
        "strdup",
        "strndup",
        "getline",
        "getline",
        "asprintf",
        "reallocarray",
    ]
    assert sizes[3] > sizes[2]  # the long line grew the buffer
    live = [sizes[0], sizes[0] + sizes[1]]
    live += [live[-1] + sizes[2], live[-1] + sizes[3]]
    live += [live[-1] + sizes[4], live[-1] + sizes[4] + sizes[5]]

    prints = [
        s
        for s in run.snapshots
        if run.source.splitlines()[s.line - 1].lstrip().startswith("printf")
    ]
    assert [run.heap(s).live_bytes for s in prints] == live
    assert all(run.heap(s).untracked_blocks == 0 for s in run.snapshots)
    assert run.leaks == []
    report = run.exit_report()
    assert (report.lost_blocks, report.still_reachable_blocks) == (0, 0)


def test_stdio_noise_is_not_user_heap(settings: Settings) -> None:
    run = heap_trace("journal_stdio_noise.c", settings)
    assert run.completed.exit_code == 0
    assert "done\n" in run.stdout
    assert all(s.memory_warnings == [] for s in run.snapshots)
    assert all(run.heap(s).live_blocks == 0 for s in run.snapshots)
    assert run.heap(run.snapshots[-1]).total_allocs == 0
    report = run.exit_report()
    assert report.model_dump(exclude={"blocks"}) == dict.fromkeys(
        report.model_dump(exclude={"blocks"}), 0
    )
    assert report.blocks == []


def test_oob_on_runtime_sized_blocks(settings: Settings) -> None:
    run = heap_trace("journal_oob_runtime.c", settings, stdin="5\n")
    assert run.completed.exit_code == 0
    found = sorted((w.line, w.expression, w.index, w.length) for w in run.warnings("out_of_bounds"))
    assert found == [
        (run.line("d[4] = 'x';"), "d[4]", 4, 4),
        (run.line("b[n] = 1;"), "b[n]", 5, 5),
    ]


# --------------------------------------------------------------------------- presets
PRESETS = Path(__file__).resolve().parents[3] / "frontend" / "src" / "presets" / "c"
PRESET_WARNINGS: dict[str, list[tuple[str, str]]] = {
    "leak_and_uaf.c": [
        ("leak", "kept = NULL;"),
        ("use_after_free", "int stale = gone->id;"),
    ],
}
"""Expected ``(kind, line text)`` warnings per preset (M14's); every other preset has none."""


@pytest.mark.parametrize("preset", sorted(p.name for p in PRESETS.glob("*.c")))
def test_presets_still_trace_cleanly(settings: Settings, preset: str) -> None:
    source = (PRESETS / preset).read_text()
    run = HeapTrace(source, list(TraceEngine(settings).run(source)))
    assert run.completed.exit_code == 0
    found = sorted({(w.kind, w.line) for s in run.snapshots for w in s.memory_warnings})
    expected = sorted((kind, run.line(text)) for kind, text in PRESET_WARNINGS.get(preset, []))
    assert found == expected
    assert run.verdicts() <= {"complete", "inconclusive"}


def test_uninitialised_stack_bytes_are_the_same_every_run(settings: Settings) -> None:
    """The shim's constructor runs before ``main``: whatever it leaves on the stack must not
    vary between runs (a ``struct stat`` would bring the journal file's timestamps)."""
    outputs = {heap_trace("journal_uninitialised.c", settings).stdout for _ in range(3)}
    assert len(outputs) == 1


def test_program_truncating_the_journal_cannot_crash_the_backend(settings: Settings) -> None:
    """A short journal is read with ``pread``, never through a mapping past its end (which
    raised SIGBUS in the server process): the trace completes with leak checks off. The
    program's own next journal write faults in its own process, which only ends its trace."""
    run = heap_trace("journal_truncated.c", settings)
    assert run.completed.signal == "SIGBUS"
    assert "untracked" in run.verdicts()
    assert not run.leaks


def test_program_swapping_the_journal_path_cannot_block_the_backend(settings: Settings) -> None:
    """The backend opens the journal before the program runs and keeps that descriptor, so
    a FIFO left at its path is never opened (which blocked the trace forever)."""
    run = heap_trace("journal_swapped_for_fifo.c", settings)
    assert run.completed.exit_code == 0
    assert run.verdicts() == {"complete"}
    assert run.heap(run.snapshots[-1]).total_allocs == 1


def test_library_allocated_argument_stays_a_root_while_the_line_calls_into_user_code(
    settings: Settings,
) -> None:
    """``both(strdup("x"), make("left"))``: while ``make`` runs, the ``strdup`` block is held
    by ``main``'s temporaries only (a false leak on arm64 before the fix)."""
    run = heap_trace("journal_library_arg_before_call.c", settings)
    assert run.completed.exit_code == 0
    assert [(w.line, w.allocation.size if w.allocation else None) for w in run.leaks] == [
        (run.line('strdup("dropped")'), 8)
    ]
    assert run.verdicts() == {"complete"}
