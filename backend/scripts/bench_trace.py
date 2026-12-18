"""Time the trace engine on one C file and count the GDB/MI commands it sends.

Usage: ``uv run python scripts/bench_trace.py FIXTURE.c [--runs 5] [--mode into|over]``

Each run traces the file with the real engine in a fresh workspace. The script prints one
JSON object: the median wall time in seconds, the snapshot count of the last run, and the
MI commands of the last run keyed by verb, plus ``#batches`` (the number of writes to GDB).
MI counts are deterministic for a given toolchain; wall time is not, so CI asserts counts.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from tracelab.config import Settings
from tracelab.contracts.snapshot import CompileErrorEvent, ErrorEvent, ExecutionSnapshot
from tracelab.gdb.mi_transport import MiTransport
from tracelab.trace.engine import TraceEngine

BATCHES = "#batches"


def count_mi(commands: Iterable[str]) -> dict[str, int]:
    """Count MI commands by their verb (the first word)."""
    counts: Counter[str] = Counter()
    for command in commands:
        words = command.split(maxsplit=1)
        if words:
            counts[words[0]] += 1
    return dict(counts)


def median(samples: Sequence[float]) -> float:
    ordered = sorted(samples)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2


@contextmanager
def recording_commands() -> Iterator[list[list[str]]]:
    """Record every ``MiTransport.send_many`` batch while the block runs."""
    batches: list[list[str]] = []
    original = MiTransport.send_many

    def send_many(self: MiTransport, commands: Iterable[str], timeout: float) -> list[int]:
        batch = list(commands)
        if batch:
            batches.append(batch)
        return original(self, batch, timeout)

    MiTransport.send_many = send_many  # type: ignore[method-assign]
    try:
        yield batches
    finally:
        MiTransport.send_many = original  # type: ignore[method-assign]


def trace_once(code: str, settings: Settings, mode: str) -> tuple[float, int, dict[str, int]]:
    with recording_commands() as batches:
        started = time.perf_counter()
        stops = 0
        for event in TraceEngine(settings).run(code, mode="over" if mode == "over" else "into"):
            if isinstance(event, ExecutionSnapshot):
                stops += 1
            elif isinstance(event, ErrorEvent):  # a failed trace has no meaningful timing
                raise SystemExit(f"trace failed: {event.error_type}: {event.detail}")
            elif isinstance(event, CompileErrorEvent):
                raise SystemExit(f"compile failed:\n{event.stderr}")
        elapsed = time.perf_counter() - started
    counts = count_mi(command for batch in batches for command in batch)
    counts[BATCHES] = len(batches)
    return elapsed, stops, counts


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--mode", choices=("into", "over"), default="into")
    args = parser.parse_args(argv)
    code = args.fixture.read_text(encoding="utf-8")
    times: list[float] = []
    stops = 0
    counts: dict[str, int] = {}
    with tempfile.TemporaryDirectory(prefix="tracelab-bench-") as workspace:
        settings = Settings(workspace_root=Path(workspace))
        for _ in range(max(1, args.runs)):
            elapsed, stops, counts = trace_once(code, settings, args.mode)
            times.append(elapsed)
    report = {
        "median_s": round(median(times), 3),
        "stops": stops,
        "mi": dict(sorted(counts.items(), key=lambda item: -item[1])),
    }
    json.dump(report, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
