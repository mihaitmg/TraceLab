"""Live leak detection, heap accounting and the exit heap report on real compiled C."""

from __future__ import annotations

import shutil

import pytest

from tracelab.config import Settings
from tracelab.contracts.protocol import TraceMode
from tracelab.valgrind.runner import run_memcheck

from .conftest import fixture_source
from .heap_trace import heap_trace

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("no_leftovers")]


def test_memcheck_categories_live_leaks(settings: Settings) -> None:
    run = heap_trace("memcheck_categories.c", settings)
    assert run.completed.exit_code == 0
    leaks = run.leaks
    assert len(leaks) == 2
    assert {w.line for w in leaks} == {run.line("chain = NULL;")}
    assert {w.function for w in leaks} == {"main"}
    assert {(w.leak_kind, w.expression) for w in leaks} == {
        ("definite", "chain"),
        ("indirect", "chain->next"),
    }
    for warning in leaks:
        assert warning.allocation is not None
        assert warning.allocation.line == run.line("struct Link *link = malloc")
        assert warning.allocation.function == "make_link"
        assert warning.allocation.size == 16
    # The 64-byte buffer stays reachable through the global interior pointer.
    assert all(w.line != run.line("buffer = NULL;") for w in leaks)


def test_memcheck_categories_heap_stats_at_last_stop(settings: Settings) -> None:
    run = heap_trace("memcheck_categories.c", settings)
    stats = run.heap(run.snapshots[-1])
    assert stats.total_allocs == 5
    assert stats.total_allocated_bytes == 128
    assert stats.total_frees == 1
    assert stats.total_freed_bytes == 16
    assert stats.live_bytes == 112
    assert stats.live_blocks == 4
    assert stats.leaked_bytes == 32
    assert stats.leaked_blocks == 2
    assert stats.peak_bytes == 128
    assert stats.untracked_blocks == 0


def test_memcheck_categories_exit_report(settings: Settings) -> None:
    report = heap_trace("memcheck_categories.c", settings).exit_report()
    assert (report.still_reachable_bytes, report.still_reachable_blocks) == (16, 1)
    assert (report.possibly_lost_bytes, report.possibly_lost_blocks) == (64, 1)
    assert (report.lost_bytes, report.lost_blocks) == (32, 2)


# --------------------------------------------------------------------------- leak_and_uaf
def test_leak_and_uaf_reports_kept_on_its_overwrite_line(settings: Settings) -> None:
    run = heap_trace("leak_and_uaf.c", settings)
    (leak,) = run.leaks
    assert leak.line == run.line("kept = NULL;")
    assert leak.expression == "kept"
    assert leak.allocation is not None
    assert leak.allocation.line == run.line("struct Cell *kept = malloc")


# --------------------------------------------------------------------------- leak_patterns
def test_leak_patterns_into_mode(settings: Settings) -> None:
    run = heap_trace("leak_patterns.c", settings)
    assert run.completed.exit_code == 0
    leaks = run.leaks
    assert sorted(w.line for w in leaks) == sorted(
        [run.line("make_node(4);"), run.line("drop_local();"), run.line("spare = make_node(6);")]
    )
    assert {w.function for w in leaks} == {"main"}
    assert {w.leak_kind for w in leaks} == {"definite"}
    assert {w.expression for w in leaks} == {"node", "temp", "spare"}
    for warning in leaks:
        assert warning.allocation is not None
        assert warning.allocation.line == run.line("struct Node *node = malloc")

    unjudged = [(s.step, s.line, run.heap(s).leak_check) for s in run.snapshots]
    assert [u for u in unjudged if u[2] != "complete"] == []

    stats = run.heap(run.snapshots[-1])
    assert stats.total_allocs == 10
    assert stats.total_allocated_bytes == 392
    assert stats.total_frees == 6
    assert stats.total_freed_bytes == 328
    assert stats.live_bytes == 64
    assert stats.leaked_bytes == 48
    assert stats.peak_bytes == 384

    leaked = {w.address for w in leaks}
    shown = False
    for snap in run.snapshots:
        cards = {n.id for n in snap.graph.nodes if n.status == "leaked"}
        assert cards <= leaked
        shown = shown or bool(cards)
        if snap.logical_graph is not None:
            assert not {n.id for n in snap.logical_graph.nodes} & leaked
    assert shown
    assert {n.id for n in run.snapshots[-1].graph.nodes if n.status == "leaked"} == leaked


def test_leak_patterns_over_mode_reports_the_same_leaks(settings: Settings) -> None:
    """Frees inside stepped-over calls are journaled: ``over`` mode stays exact, and each
    loss is reported on the ``main`` line whose call dropped the block."""
    into = heap_trace("leak_patterns.c", settings)
    over = heap_trace("leak_patterns.c", settings, mode="over")
    assert over.completed.exit_code == 0
    assert sorted(w.line for w in over.leaks) == sorted(w.line for w in into.leaks)
    assert {w.leak_kind for w in over.leaks} == {"definite"}
    assert {over.heap(s).leak_check for s in over.snapshots} == {"complete"}
    assert over.heap(over.snapshots[-1]) == into.heap(into.snapshots[-1])
    unstepped = {"blocks": {"__all__": {"allocation": {"step"}}}}  # fewer stops in over mode
    assert over.exit_report().model_dump(exclude=unstepped) == into.exit_report().model_dump(
        exclude=unstepped
    )


def test_over_mode_reports_leak_on_call_line(settings: Settings) -> None:
    run = heap_trace("journal_over_mode.c", settings, mode="over")
    assert run.completed.exit_code == 0
    (leak,) = run.leaks
    assert leak.line == run.line("helper();")
    assert leak.leak_kind == "definite"
    assert leak.allocation is not None
    assert leak.allocation.line == run.line("int *lost = malloc")
    assert {run.heap(s).leak_check for s in run.snapshots} == {"complete"}
    stats = run.heap(run.snapshots[-1])
    assert (stats.total_allocs, stats.total_frees) == (3, 2)
    assert run.exit_report().lost_blocks == 1


def test_truncated_graph_pauses_leak_check(settings: Settings) -> None:
    capped = settings.model_copy(update={"max_graph_nodes": 1})
    run = heap_trace("leak_patterns.c", capped)
    truncated = [s for s in run.snapshots if run.heap(s).leak_check == "truncated"]
    assert truncated
    assert all(not any(w.kind == "leak" for w in s.memory_warnings) for s in truncated)


@pytest.mark.skipif(shutil.which("valgrind") is None, reason="valgrind is required")
@pytest.mark.parametrize("name", ["leak_patterns.c", "memcheck_categories.c"])
def test_live_exit_report_matches_memcheck(settings: Settings, name: str) -> None:
    live = heap_trace(name, settings).exit_report()
    audit = run_memcheck(fixture_source(name), None, settings)
    assert audit.status == "completed"
    leaks = audit.leak_summary
    assert leaks.definitely_lost_bytes + leaks.indirectly_lost_bytes == live.lost_bytes
    assert leaks.possibly_lost_bytes == live.possibly_lost_bytes
    assert leaks.still_reachable_bytes == live.still_reachable_bytes


def test_completed_event_has_no_exit_report_after_a_crash(settings: Settings) -> None:
    run = heap_trace("segfault.c", settings)
    assert run.completed.signal == "SIGSEGV"
    assert run.completed.heap_exit is None


# --------------------------------------------------------------------------- journaled tables
def test_blocks_held_by_helper_tables_never_leak(settings: Settings) -> None:
    """Helper-returned ``calloc`` tables (brk and mmap'd, local and global) are journaled
    with their exact size; a block they hold must never be reported lost after
    ``a = NULL;`` (``inconclusive`` is allowed where a table exceeds the scan budget)."""
    run = heap_trace("untracked_tables.c", settings)
    assert run.completed.exit_code == 0
    assert run.leaks == []
    drops = {run.line(f"{name} = NULL;") for name in "abcd"}
    judged = [s for s in run.snapshots if s.step > 1 and run.snapshots[s.step - 2].line in drops]
    assert len(judged) == len(drops)
    for snap in judged:
        assert run.heap(snap).leak_check in {"complete", "inconclusive"}
        assert run.heap(snap).leaked_blocks == 0
        assert run.heap(snap).untracked_blocks == 0
    last = run.heap(run.snapshots[-1])
    assert (last.total_allocs, last.total_frees) == (8, 8)
    assert last.live_bytes == 0
    assert run.exit_report().lost_blocks == 0


# --------------------------------------------------------------------------- one-line helpers
def test_one_line_helpers_neither_leak_nor_hide_later_calls(settings: Settings) -> None:
    """A one-line function whose line calls a user function returns mid-line twice.

    ``return wrap(value);`` keeps the block in flight at ``rewrap``'s closing brace, and
    ``release(wrap(2))`` must still enter ``release`` after ``wrap`` returns: stepping it
    over would free the block unseen.
    """
    run = heap_trace("one_line_helpers.c", settings)
    assert run.completed.exit_code == 0
    assert run.leaks == []
    entered = {(s.call_stack[-1], s.line) for s in run.snapshots}
    assert ("release", run.line("free(node);")) in entered
    assert all(run.heap(s).leaked_blocks == 0 for s in run.snapshots)
    assert {run.heap(s).leak_check for s in run.snapshots} == {"complete"}


def test_one_line_function_with_a_second_user_call_stays_exact(settings: Settings) -> None:
    """``touch(n)`` runs untraced once ``make_node`` returns into ``grab``'s only line;
    the journal still sees every allocation and free, so the leak check stays on."""
    run = heap_trace("one_line_repeat.c", settings)
    assert run.completed.exit_code == 0
    assert run.leaks == []
    assert {run.heap(s).leak_check for s in run.snapshots} == {"complete"}
    assert run.exit_report().lost_blocks == 0


# --------------------------------------------------------------------------- journaled releases
@pytest.mark.parametrize(
    ("name", "verdicts"),
    [
        ("untraced_loop_frees.c", {"complete"}),
        ("untraced_loop_allocs.c", {"complete"}),
        ("untraced_reallocarray.c", {"complete"}),
        ("untraced_getline.c", {"complete"}),
        # The keys sit in libc's tsearch nodes: pinned when handed to tsearch.
        ("untraced_callback.c", {"complete"}),
    ],
)
def test_journal_keeps_ledger_exact(settings: Settings, name: str, verdicts: set[str]) -> None:
    """Each program releases tracked blocks where no stop sees the call (a one-line loop,
    a libc call that reallocates, a freeing callback). The journal records every one, so
    leak checks stay on, nothing leaks and the exit report holds no live byte."""
    run = heap_trace(name, settings)
    assert run.completed.exit_code == 0
    assert run.leaks == []
    unjudged = [(s.step, s.line, run.heap(s).leak_check) for s in run.snapshots]
    assert [u for u in unjudged if u[2] not in verdicts] == []
    last = run.heap(run.snapshots[-1])
    assert last.live_bytes == 0
    assert last.total_allocs == last.total_frees
    report = run.exit_report()
    assert report.lost_blocks == 0
    assert report.still_reachable_bytes == 0


def test_thread_spawn_hides_roots(settings: Settings) -> None:
    """A worker thread holds (then frees) the only pointer to its block: accounting stays
    exact, but from the ``pthread_create`` line on no verdict is claimed."""
    run = heap_trace("untraced_thread.c", settings)
    assert run.completed.exit_code == 0
    assert run.leaks == []
    spawn = run.line("pthread_create(&thread, NULL, worker, arg);")
    first = next(i for i, s in enumerate(run.snapshots) if s.line == spawn)
    assert {run.heap(s).leak_check for s in run.snapshots[: first + 1]} == {"complete"}
    assert {run.heap(s).leak_check for s in run.snapshots[first + 1 :]} == {"inconclusive"}
    last = run.heap(run.snapshots[-1])
    assert (last.total_allocs, last.total_frees) == (2, 2)
    assert (last.total_allocated_bytes, last.total_freed_bytes) == (8, 8)
    assert last.live_bytes == 0
    assert run.completed.heap_exit is None


@pytest.mark.parametrize("mode", ["into", "over"])
def test_thread_spawned_by_a_helper_hides_roots(settings: Settings, mode: TraceMode) -> None:
    """In ``over`` mode no stepped line shows ``pthread_create``: GDB's thread notification
    must still hide roots before ``value = NULL;`` leaves the worker the only pointer."""
    run = heap_trace("journal_thread_helper.c", settings, mode=mode)
    assert run.completed.exit_code == 0
    assert run.leaks == []
    drop = run.line("value = NULL;")
    after = [s for i, s in enumerate(run.snapshots) if i and run.snapshots[i - 1].line == drop]
    assert after
    assert run.heap(after[0]).leak_check == "inconclusive"
    last = run.heap(run.snapshots[-1])
    assert (last.total_allocs, last.total_frees, last.live_bytes) == (1, 1, 0)
    assert run.completed.heap_exit is None


# --------------------------------------------------------------------------- library-retained
def test_library_retained_blocks_never_leak(settings: Settings) -> None:
    """``putenv``, ``setvbuf`` and ``tsearch`` keep the blocks they are handed: dropping the
    program's own pointer is no leak, and the blocks are still reachable at exit."""
    run = heap_trace("journal_library_retained.c", settings)
    assert run.completed.exit_code == 0
    assert run.leaks == []
    assert {run.heap(s).leak_check for s in run.snapshots} == {"complete"}
    report = run.exit_report()
    assert (report.lost_blocks, report.possibly_lost_blocks) == (0, 0)
    assert report.still_reachable_blocks == 6
    assert report.still_reachable_bytes == 13 + 8192 + 3 * 2 + 13


def test_library_retention_inside_a_stepped_over_helper_hides_roots(settings: Settings) -> None:
    """In ``over`` mode ``export_setting`` hands its copy to ``putenv`` out of sight: no
    leak, and no verdict from that call on."""
    run = heap_trace("journal_library_retained.c", settings, mode="over")
    assert run.completed.exit_code == 0
    assert run.leaks == []
    call = run.line('export_setting("TRACELAB_B=2");')
    first = next(i for i, s in enumerate(run.snapshots) if s.line == call)
    assert {run.heap(s).leak_check for s in run.snapshots[: first + 1]} == {"complete"}
    assert {run.heap(s).leak_check for s in run.snapshots[first + 1 :]} == {"inconclusive"}
    assert run.completed.heap_exit is None


# --------------------------------------------------------------------------- struct_typedef_shapes
def test_typedefs_around_a_struct_are_never_read_as_the_struct(settings: Settings) -> None:
    run = heap_trace("struct_typedef_shapes.c", settings)
    assert run.completed.exit_code == 0
    assert run.leaks == []  # ``pair[1].next`` holds its block all along
    assert run.exit_report().lost_blocks == 0

    nodes = [n for s in run.snapshots if s.call_stack[-1] == "callbacks" for n in s.graph.nodes]
    sized = {n.id for n in nodes if n.allocation is not None}
    assert {n.id for n in nodes} == sized, "a function or a stack word was drawn as a struct"

    linked = next(s for s in run.snapshots if s.line == run.line("int total = made->key"))
    assert [e.label for e in linked.graph.edges] == ["slots[1]"]


def test_a_callback_returning_a_struct_hides_no_pointer(settings: Settings) -> None:
    run = heap_trace("struct_typedef_shapes.c", settings)
    callbacks = [s for s in run.snapshots if s.call_stack[-1] == "callbacks"]
    stats = run.heap(next(s for s in callbacks if s.line == run.line("kit->id = 5;")))
    assert stats.leak_check == "complete"


def test_a_callback_returning_a_struct_shows_the_function_it_holds(settings: Settings) -> None:
    run = heap_trace("struct_typedef_shapes.c", settings)
    shown = next(s for s in run.snapshots if s.line == run.line("total += spelled == make"))
    values = shown.stack_frames.locals
    assert values["spelled"] == values["make"]


# --------------------------------------------------------------------------- tcache metadata
def test_live_structs_are_never_taken_for_tcache_metadata(settings: Settings) -> None:
    run = heap_trace("live_cursors.c", settings)
    assert run.completed.exit_code == 0
    nodes = [n for s in run.snapshots for n in s.graph.nodes]
    assert {n.freed_via for n in nodes} <= {None, "free"}
    assert run.warnings("use_after_free") == []
    assert run.verdicts() == {"complete"}


def test_counters_passing_their_page_number_are_never_taken_for_metadata(
    settings: Settings,
) -> None:
    """The first word of a freed chunk may hold its page number, and so may a counter."""
    run = heap_trace("live_counters.c", settings)
    assert run.completed.exit_code == 0
    nodes = [n for s in run.snapshots for n in s.graph.nodes]
    assert {n.freed_via for n in nodes} <= {None, "free"}
    assert run.warnings("use_after_free") == []
    assert run.verdicts() == {"complete"}


def test_live_packed_structs_are_never_taken_for_tcache_metadata(settings: Settings) -> None:
    run = heap_trace("packed_links.c", settings)
    released = run.line("free(pool);")
    live = run.snapshots[: next(i for i, s in enumerate(run.snapshots) if s.line == released) + 1]
    nodes = [n for s in live for n in s.graph.nodes]
    assert len({n.id for n in nodes}) == 17
    assert {n.freed_via for n in nodes} == {None}
    assert run.warnings("use_after_free") == []


def test_live_structs_holding_a_safe_link_and_a_key_lookalike_stay_live(
    settings: Settings,
) -> None:
    """Page number then a negative word: only the process's own tcache key means freed."""
    run = heap_trace("tcache_lookalike.c", settings)
    assert run.completed.exit_code == 0
    nodes = [n for s in run.snapshots for n in s.graph.nodes]
    assert {n.freed_via for n in nodes} <= {None, "free"}
    assert run.warnings("use_after_free") == []
    assert run.verdicts() == {"complete"}


def test_blocks_freed_out_of_sight_are_found_by_their_tcache_metadata(settings: Settings) -> None:
    run = heap_trace("hidden_free.c", settings)
    last = run.snapshots[-1]
    assert [n.freed_via for n in last.graph.nodes] == ["tcache"] * 5
    assert run.heap(last).leak_check == "untracked"
