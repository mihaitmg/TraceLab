"""Live leak detection, heap accounting and the exit heap report on real compiled C."""

from __future__ import annotations

import shutil
from dataclasses import dataclass

import pytest

from tracelab.config import Settings
from tracelab.contracts.protocol import TraceMode
from tracelab.contracts.snapshot import (
    CompletedEvent,
    ExecutionSnapshot,
    HeapExitReport,
    HeapStats,
    MemoryWarning,
    TraceEvent,
)
from tracelab.trace.engine import TraceEngine
from tracelab.valgrind.runner import run_memcheck

from .conftest import fixture_source

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("no_leftovers")]


def line_of(source: str, text: str) -> int:
    """The 1-based line of the only source line containing ``text``."""
    hits = [n for n, line in enumerate(source.splitlines(), start=1) if text in line]
    assert len(hits) == 1, f"{text!r} found on lines {hits}"
    return hits[0]


@dataclass
class HeapTrace:
    source: str
    events: list[TraceEvent]

    @property
    def snapshots(self) -> list[ExecutionSnapshot]:
        return [e for e in self.events if isinstance(e, ExecutionSnapshot)]

    @property
    def completed(self) -> CompletedEvent:
        last = self.events[-1]
        assert isinstance(last, CompletedEvent), last
        return last

    @property
    def leaks(self) -> list[MemoryWarning]:
        return [w for s in self.snapshots for w in s.memory_warnings if w.kind == "leak"]

    def line(self, text: str) -> int:
        return line_of(self.source, text)

    def heap(self, snap: ExecutionSnapshot) -> HeapStats:
        assert snap.heap is not None, f"step {snap.step} has no heap stats"
        return snap.heap

    def exit_report(self) -> HeapExitReport:
        report = self.completed.heap_exit
        assert report is not None
        return report


def heap_trace(name: str, settings: Settings, mode: TraceMode = "into") -> HeapTrace:
    source = fixture_source(name)
    events = list(TraceEngine(settings).run(source, mode=mode))
    return HeapTrace(source, events)


# --------------------------------------------------------------------------- memcheck_categories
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


def test_leak_patterns_over_mode_disables_leak_check(settings: Settings) -> None:
    run = heap_trace("leak_patterns.c", settings, mode="over")
    assert run.leaks == []
    first = run.line("struct Node *list = make_node(1);")
    (at,) = [s.step for s in run.snapshots if s.line == first]
    after = [s for s in run.snapshots if s.step > at]
    assert after
    assert {run.heap(s).leak_check for s in after} == {"untracked"}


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


# --------------------------------------------------------------------------- untracked tables
def test_blocks_held_by_untracked_tables_never_leak(settings: Settings) -> None:
    """Helper-returned ``calloc`` tables (brk and mmap'd, local and global) stay untracked;
    a tracked block they hold must never be reported lost after ``a = NULL;``."""
    run = heap_trace("untracked_tables.c", settings)
    assert run.completed.exit_code == 0
    assert run.leaks == []
    drops = {run.line(f"{name} = NULL;") for name in "abcd"}
    judged = [s for s in run.snapshots if s.step > 1 and run.snapshots[s.step - 2].line in drops]
    assert len(judged) == len(drops)
    for snap in judged:
        assert run.heap(snap).leak_check in {"complete", "inconclusive"}
        assert run.heap(snap).leaked_blocks == 0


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
    assert run.heap(run.snapshots[-1]).leak_check == "complete"


def test_one_line_function_with_a_second_user_call_disables_leak_check(settings: Settings) -> None:
    """``touch(n)`` runs untraced once ``make_node`` returns into ``grab``'s only line."""
    run = heap_trace("one_line_repeat.c", settings)
    assert run.completed.exit_code == 0
    assert run.leaks == []
    after = [s for s in run.snapshots if s.line == run.line("free(kept);")]
    assert after
    assert run.heap(after[0]).leak_check == "untracked"


# --------------------------------------------------------------------------- untraced releases
@pytest.mark.parametrize(
    ("name", "gate_line"),
    [
        ("untraced_loop_frees.c", "for (int i = 0; i < 3; i++) free(bufs[i]);"),
        ("untraced_loop_allocs.c", "for (i = 0; i < 3; i++) rows[i] = malloc(16);"),
        ("untraced_reallocarray.c", "p = reallocarray(p, 100, sizeof *p);"),
        ("untraced_getline.c", "getline(&line, &cap, f);"),
        ("untraced_callback.c", "tdestroy(root, release);"),
        ("untraced_thread.c", "pthread_create(&thread, NULL, worker, arg);"),
    ],
)
def test_frees_the_trace_cannot_see_disable_leak_check(
    settings: Settings, name: str, gate_line: str
) -> None:
    """Each program releases tracked blocks out of sight (a one-line loop, a libc call
    that reallocates, a callback or a thread). None may be reported leaked: from the
    step after ``gate_line`` on, leak checks are off and no exit report is claimed."""
    run = heap_trace(name, settings)
    assert run.completed.exit_code == 0
    assert run.leaks == []
    gate = run.line(gate_line)
    after = [s for i, s in enumerate(run.snapshots) if i and run.snapshots[i - 1].line == gate]
    assert after, f"no stop after line {gate}"
    assert run.heap(after[0]).leak_check == "untracked"
    assert run.heap(run.snapshots[-1]).leak_check == "untracked"
    assert run.completed.heap_exit is None
