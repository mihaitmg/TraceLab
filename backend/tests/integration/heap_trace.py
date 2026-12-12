"""Run a fixture through the trace engine and read its heap verdicts (shared by tests)."""

from __future__ import annotations

from dataclasses import dataclass

from tracelab.config import Settings
from tracelab.contracts.protocol import RecordingWindow, TraceMode
from tracelab.contracts.snapshot import (
    CompletedEvent,
    ErrorEvent,
    ExecutionSnapshot,
    HeapExitReport,
    HeapStats,
    MemoryWarning,
    TraceEvent,
)
from tracelab.trace.engine import TraceEngine

from .conftest import fixture_source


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
        return self.warnings("leak")

    def warnings(self, kind: str) -> list[MemoryWarning]:
        return [w for s in self.snapshots for w in s.memory_warnings if w.kind == kind]

    def verdicts(self) -> set[str]:
        return {self.heap(s).leak_check for s in self.snapshots}

    @property
    def stdout(self) -> str:
        parts = [s.stdout_delta or "" for s in self.snapshots]
        return "".join(parts) + (self.completed.stdout_delta or "")

    def line(self, text: str) -> int:
        return line_of(self.source, text)

    def heap(self, snap: ExecutionSnapshot) -> HeapStats:
        assert snap.heap is not None, f"step {snap.step} has no heap stats"
        return snap.heap

    def exit_report(self) -> HeapExitReport:
        report = self.completed.heap_exit
        assert report is not None
        return report


def heap_trace(
    name: str,
    settings: Settings,
    mode: TraceMode = "into",
    stdin: str | None = None,
    window: RecordingWindow | None = None,
) -> HeapTrace:
    source = fixture_source(name)
    events = list(TraceEngine(settings).run(source, mode=mode, stdin=stdin, window=window))
    # Fail on the trace's own error, not on a missing snapshot further down the test.
    assert events, f"{name}: the trace emitted no events"
    assert not isinstance(events[-1], ErrorEvent), f"{name}: the trace failed: {events[-1]!r}"
    return HeapTrace(source, events)


# --------------------------------------------------------------------------- memcheck_categories
