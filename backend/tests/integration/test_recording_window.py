"""Recording windows: native fast-forward to the start bound, then an exact trace."""

from __future__ import annotations

import threading
import time

import pytest

from tracelab.config import Settings
from tracelab.contracts.protocol import RecordingWindow, WindowBound
from tracelab.contracts.snapshot import CompletedEvent, ErrorEvent, ExecutionSnapshot, MemoryWarning
from tracelab.trace.engine import TraceEngine

from .conftest import fixture_source
from .heap_trace import HeapTrace, heap_trace, line_of

pytestmark = pytest.mark.integration

_BEFORE_MAIN = """\
#include <stdlib.h>
__attribute__((constructor)) static void prepare(void) { DEATH }
int main(void) {
    int x = 1;
    return x;
}
"""


def _start(name: str, text: str, hit: int = 1) -> RecordingWindow:
    return RecordingWindow(start=WindowBound(line=line_of(fixture_source(name), text), hit=hit))


def _counters(trace: HeapTrace, snap: ExecutionSnapshot) -> tuple[int, ...]:
    heap = trace.heap(snap)
    return (
        heap.live_bytes,
        heap.live_blocks,
        heap.total_allocated_bytes,
        heap.total_allocs,
        heap.total_freed_bytes,
        heap.total_frees,
    )


def _leak_key(warning: MemoryWarning) -> tuple[object, ...]:
    size = warning.allocation.size if warning.allocation else None
    return (warning.line, warning.expression, size)


def _without_steps(trace: HeapTrace) -> dict[str, object]:
    report = trace.exit_report().model_dump()
    for block in report["blocks"]:
        block["allocation"].pop("step")
    return report


def test_window_opens_at_the_requested_hit_with_the_heap_before_it(settings: Settings) -> None:
    window = _start("window_basic.c", "head = insert(head, i * 10);", hit=5)
    trace = heap_trace("window_basic.c", settings, window=window)
    first = trace.snapshots[0]
    assert first.window is not None
    assert first.window.start_line == trace.line("head = insert(head, i * 10);")
    assert first.window.hit == 5
    assert all(s.window is None for s in trace.snapshots[1:])
    heap = trace.heap(first)
    assert heap.total_allocs == 4
    assert heap.leak_check == "complete"
    nodes = [n for n in first.graph.nodes if n.allocation is not None]
    assert len(nodes) == 4
    assert {n.allocation.step for n in nodes if n.allocation} == {0}
    assert trace.completed.window is not None
    assert trace.completed.window.start_reached is True


def test_a_window_matches_the_unwindowed_trace_from_its_opening(settings: Settings) -> None:
    call = "head = insert(head, i * 10);"
    windowed = heap_trace("window_basic.c", settings, window=_start("window_basic.c", call, 5))
    full = heap_trace("window_basic.c", settings)
    line = full.line(call)
    opening = next(
        i
        for i, s in enumerate(full.snapshots)
        if s.line == line and s.call_stack == ["main"] and full.heap(s).total_allocs == 4
    )
    tail = full.snapshots[opening:]
    assert [s.line for s in windowed.snapshots] == [s.line for s in tail]
    for mine, theirs in zip(windowed.snapshots, tail, strict=True):
        assert _counters(windowed, mine) == _counters(full, theirs)
    assert [_leak_key(w) for w in windowed.leaks] == [
        _leak_key(w) for s in tail for w in s.memory_warnings if w.kind == "leak"
    ]
    assert windowed.leaks  # the fixture drops part of its list inside the window
    # Equal but for step numbers: the windowed run counts its steps from the opening.
    assert _without_steps(windowed) == _without_steps(full)


def test_a_start_line_never_reached_records_nothing(settings: Settings) -> None:
    window = _start("window_never_reached.c", "int doubled = x * 2;")
    trace = heap_trace("window_never_reached.c", settings, window=window)
    assert trace.snapshots == []
    assert trace.completed.window is not None
    assert trace.completed.window.model_dump() == {
        "start_reached": False,
        "stop_reached": False,
        "stop_line": None,
        "tail_fast_forwarded": False,
    }
    assert trace.completed.exit_code == 0
    assert "3" in (trace.completed.stdout_delta or "")


def test_memory_handed_to_a_library_before_the_window_suspends_leak_verdicts(
    settings: Settings,
) -> None:
    window = _start("window_retained_before.c", "int *values = malloc(4 * sizeof *values);")
    trace = heap_trace("window_retained_before.c", settings, window=window)
    assert trace.snapshots
    assert trace.verdicts() == {"inconclusive"}
    assert trace.leaks == []


def test_a_window_after_many_journal_laps_keeps_an_exact_ledger(settings: Settings) -> None:
    # 60,000 records over 4,096-record laps: 14 laps spilled before the window opens.
    laps = settings.model_copy(update={"alloc_journal_capacity": 4096})
    window = _start("window_spill_heavy.c", "struct Pair *first = malloc(sizeof *first);")
    trace = heap_trace("window_spill_heavy.c", laps, stdin="30000\n", window=window)
    first = trace.heap(trace.snapshots[0])
    assert first.total_allocs == 30_000
    assert first.total_frees == 30_000
    assert trace.verdicts() == {"complete"}
    assert trace.heap(trace.snapshots[-1]).total_allocs == 30_002


def test_a_thread_started_before_the_window_suspends_leak_verdicts(settings: Settings) -> None:
    window = _start("window_thread_before.c", "int *copy = malloc(sizeof *copy);")
    trace = heap_trace("window_thread_before.c", settings, window=window)
    assert trace.snapshots
    assert trace.verdicts() == {"inconclusive"}


def test_a_start_line_behind_an_endless_loop_times_out_and_reaps_everything(
    settings: Settings, no_leftovers: None
) -> None:
    quick = settings.model_copy(update={"session_timeout_sec": 2.0})
    source = fixture_source("window_infinite_before.c")
    line = line_of(source, 'printf("unreachable')
    engine = TraceEngine(quick)
    window = RecordingWindow(start=WindowBound(line=line))
    events = list(engine.run(source, window=window))
    assert len(events) == 1
    error = events[0]
    assert isinstance(error, ErrorEvent)
    assert error.error_type == "TimeoutError"
    assert f"start line {line} was not reached" in error.detail
    assert engine.session is not None
    assert not engine.session.transport.alive


def test_cancelling_during_the_fast_forward_ends_the_stream_promptly(
    settings: Settings, no_leftovers: None
) -> None:
    source = fixture_source("window_infinite_before.c")
    cancel = threading.Event()
    engine = TraceEngine(settings, cancel_event=cancel)
    window = RecordingWindow(start=WindowBound(line=line_of(source, 'printf("unreachable')))
    stream = engine.run(source, window=window)
    cancelled_at: list[float] = []

    def cancel_soon() -> None:
        time.sleep(1.0)
        cancelled_at.append(time.monotonic())
        cancel.set()

    timer = threading.Thread(target=cancel_soon)
    timer.start()
    assert list(stream) == []
    ended = time.monotonic()
    timer.join()
    # Far below the 60 s session limit: the cancel, not a timeout, ended it (CI-safe).
    assert ended - cancelled_at[0] < 2.0
    assert engine.session is not None
    assert not engine.session.transport.alive


@pytest.mark.parametrize("hit", [1, 2])
def test_pre_window_blocks_in_caller_temporaries_are_never_falsely_leaked(
    settings: Settings, hit: int
) -> None:
    name = "window_inflight_caller.c"
    window = _start(name, "char *copy = malloc(strlen(text) + 1);", hit=hit)
    trace = heap_trace(name, settings, window=window)
    assert trace.snapshots[0].call_stack == ["main", "make"]
    late = trace.line("lost_late = NULL;")
    assert [(w.line, w.expression) for w in trace.leaks] == [(late, "lost_late")]
    last = trace.heap(trace.snapshots[-1])
    assert (last.lost_before_window_blocks, last.lost_before_window_bytes) == (1, 6)
    assert last.leaked_blocks == 2
    # Lost out of sight: reported once main is the leaf again, with no line.
    first_main = next(i for i, s in enumerate(trace.snapshots) if s.call_stack == ["main"])
    assert all(trace.heap(s).lost_before_window_blocks == 0 for s in trace.snapshots[:first_main])
    assert trace.verdicts() == {"complete"}


# ---------------------------------------------------------------------------- stop bound
def _stop(name: str, text: str, hit: int = 1) -> WindowBound:
    return WindowBound(line=line_of(fixture_source(name), text), hit=hit)


def test_a_window_stop_ends_recording_and_the_tail_runs_natively(settings: Settings) -> None:
    name = "window_basic.c"
    start = _start(name, "head = insert(head, i * 10);", hit=5).start
    stop = _stop(name, "sum += p->value;", hit=3)
    trace = heap_trace(name, settings, window=RecordingWindow(start=start, stop=stop))
    full = heap_trace(name, settings)
    last = trace.snapshots[-1]
    assert last.line == stop.line
    assert sum(s.line == stop.line for s in trace.snapshots) == 3
    outcome = trace.completed.window
    assert outcome is not None
    assert (outcome.start_reached, outcome.stop_reached, outcome.stop_line) == (
        True,
        True,
        stop.line,
    )
    assert outcome.tail_fast_forwarded is True
    assert _without_steps(trace) == _without_steps(full)
    assert "done" in (trace.completed.stdout_delta or "")
    assert trace.completed.exit_code == 0


@pytest.mark.parametrize(
    ("name", "stop_text"),
    [
        # A sentinel sees the retention line run in the tail.
        ("window_retained_after.c", "int ready = 1;"),
        # The stop line itself runs natively: resuming from it counts no hit.
        ("window_retained_after.c", "putenv(entry);"),
        # The caller finishes its suspended line (the hand-off) natively, mid-line.
        ("window_retained_in_caller.c", "return copy; /* inside the helper */"),
    ],
)
def test_memory_handed_to_a_library_after_the_window_is_never_called_lost(
    settings: Settings, name: str, stop_text: str
) -> None:
    trace = heap_trace(name, settings, window=RecordingWindow(stop=_stop(name, stop_text)))
    assert trace.completed.window is not None
    assert trace.completed.window.stop_reached is True
    assert trace.completed.exit_code == 0
    # Unknown, never "lost": libc holds the block.
    assert trace.completed.heap_exit is None


def test_a_thread_started_after_the_window_leaves_the_exit_report_unknown(
    settings: Settings,
) -> None:
    name = "window_thread_after.c"
    trace = heap_trace(name, settings, window=RecordingWindow(stop=_stop(name, "int ready = 1;")))
    assert trace.completed.window is not None
    assert trace.completed.window.stop_reached is True
    assert trace.completed.heap_exit is None


def test_a_stop_deep_in_a_recursion_still_reports_the_heap_at_exit(settings: Settings) -> None:
    name = "window_stop_deep.c"
    stop = _stop(name, "return cell; /* deepest */")
    trace = heap_trace(name, settings, stdin="n", window=RecordingWindow(stop=stop))
    full = heap_trace(name, settings, stdin="n")
    assert trace.snapshots[-1].call_stack == ["main", *["dive"] * 7]
    assert trace.snapshots[0].window is None  # no start: recording began at main
    assert all(s.window is None for s in trace.snapshots)
    report = trace.exit_report()
    assert report.lost_blocks == 1  # ``kept``
    assert _without_steps(trace) == _without_steps(full)
    assert "tail done" in (trace.completed.stdout_delta or "")


def test_a_tail_that_exits_has_its_status_and_no_exit_report(settings: Settings) -> None:
    name = "window_stop_deep.c"
    stop = _stop(name, "return cell; /* deepest */")
    trace = heap_trace(name, settings, stdin="x", window=RecordingWindow(stop=stop))
    assert trace.completed.exit_code == 3
    assert trace.completed.heap_exit is None
    assert trace.completed.window is not None
    assert trace.completed.window.stop_reached is True


def test_a_stop_inside_a_library_callback_finishes_through_the_library_to_main(
    settings: Settings,
) -> None:
    name = "window_stop_callback.c"
    window = RecordingWindow(
        start=_stop(name, "int left = *(const int *)a;"),
        stop=_stop(name, "return (left > right) - (left < right); /* compared */"),
    )
    trace = heap_trace(name, settings, window=window)
    full = heap_trace(name, settings)
    assert trace.snapshots[-1].call_stack == ["main", "compare"]
    outcome = trace.completed.window
    assert outcome is not None
    assert (outcome.stop_reached, outcome.tail_fast_forwarded) == (True, True)
    # The exit report is built once main itself returned, not inside qsort.
    assert _without_steps(trace) == _without_steps(full)
    assert trace.exit_report().still_reachable_blocks + trace.exit_report().lost_blocks == 1
    assert "sorted 1" in (trace.completed.stdout_delta or "")
    assert trace.completed.exit_code == 0


def test_both_bounds_count_breakpoint_hits_from_the_program_start(settings: Settings) -> None:
    name = "window_basic.c"
    call = "head = insert(head, i * 10);"
    window = RecordingWindow(start=_stop(name, call, hit=5), stop=_stop(name, call, hit=6))
    trace = heap_trace(name, settings, window=window)
    line = trace.line(call)
    # The 5th hit opens the window and the 6th, the next arrival, ends it.
    assert [s.line for s in trace.snapshots].count(line) == 2
    assert trace.snapshots[-1].line == line
    assert trace.heap(trace.snapshots[-1]).total_allocs == 5
    assert trace.completed.window is not None
    assert trace.completed.window.stop_reached is True


@pytest.mark.parametrize(
    ("death", "exit_code", "signal"),
    [("*(volatile int *)0 = 1;", None, "SIGSEGV"), ("exit(7);", 7, None)],
)
def test_a_program_that_dies_before_main_never_reached_a_stop_only_window(
    settings: Settings, death: str, exit_code: int | None, signal: str | None
) -> None:
    source = _BEFORE_MAIN.replace("DEATH", death)
    window = RecordingWindow(stop=WindowBound(line=line_of(source, "return x;")))
    [completed] = TraceEngine(settings).run(source, window=window)
    assert isinstance(completed, CompletedEvent)
    assert (completed.total_steps, completed.exit_code, completed.signal) == (0, exit_code, signal)
    assert completed.window is not None
    assert completed.window.start_reached is False
    assert completed.window.stop_reached is False


def test_a_stop_matching_on_the_arrival_at_main_still_records_that_step(
    settings: Settings,
) -> None:
    source = _BEFORE_MAIN.replace("DEATH", "")
    line = line_of(source, "int x = 1;")
    window = RecordingWindow(stop=WindowBound(line=line))
    snapshot, completed = TraceEngine(settings).run(source, window=window)
    assert isinstance(snapshot, ExecutionSnapshot)
    assert snapshot.line == line
    assert isinstance(completed, CompletedEvent)
    assert completed.window is not None
    assert (completed.window.start_reached, completed.window.stop_reached) == (True, True)
