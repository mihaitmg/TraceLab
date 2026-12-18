"""Re-trace every preset with the real engine into recordings for the static demo.

Usage: ``uv run python scripts/generate_demo_recordings.py PRESETS_DIR OUT_DIR``
(``make demo-recordings``). Needs gcc and gdb, like a live trace.

Each ``<stem>.c`` in PRESETS_DIR becomes ``OUT_DIR/<id>.tracelab.json``, where the id is
the stem with ``-`` for ``_`` (the frontend preset id); a sibling ``<stem>.stdin`` file is
the program's input. Frames and the terminal event are the events' wire JSON, exactly what
``/ws/trace`` sends, inside the envelope the frontend's ``buildRecording`` writes (recording
format v1), so the static demo replays them through the same strict ``parseRecording``.

``SOURCE_DATE_EPOCH`` fixes ``created_at``, and a recording whose trace did not change
keeps its file and its earlier ``created_at``. An unchanged preset then reproduces byte for
byte on the same machine and checkout: GDB disables ASLR, gcc links ``-no-pie`` and the
traces run under a fixed environment (the program inherits it, and its size moves every
stack address). Addresses can differ under another glibc, kernel or ``PATH``. A preset that
does not trace to completion keeps its previous recording and makes the run fail.
"""

from __future__ import annotations

import gzip
import json
import os
import sys
import tempfile
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from tracelab.config import Settings
from tracelab.contracts.protocol import TraceMode
from tracelab.contracts.snapshot import (
    SCHEMA_VERSION,
    CompletedEvent,
    ExecutionSnapshot,
    TraceEvent,
)
from tracelab.trace.engine import TraceEngine

RECORDING_FORMAT = "tracelab.recording"
RECORDING_VERSION = 1
RECORDING_SOURCE_NAME = "main.c"
"""The editor's file name (frontend ``DEFAULT_SOURCE_NAME``); a Vitest test pins both."""
RECORDING_SUFFIX = ".tracelab.json"
TRACE_MODE: TraceMode = "into"

Tracer = Callable[[str, str | None], Iterable[TraceEvent]]


class RecordingRefused(Exception):
    """The trace did not complete with at least one step, so it is not worth replaying."""


class NoPresetSources(Exception):
    """The presets directory holds no ``*.c`` file: most likely a mistyped path."""


@dataclass(frozen=True)
class Summary:
    preset: str
    steps: int
    raw_bytes: int
    gzip_bytes: int
    error: str | None


def preset_id(source: Path) -> str:
    return source.stem.replace("_", "-")


def preset_stdin(source: Path) -> str | None:
    sidecar = source.with_suffix(".stdin")
    return sidecar.read_text(encoding="utf-8") if sidecar.is_file() else None


def _wire(event: TraceEvent) -> Any:
    return json.loads(event.model_dump_json())


def build_recording(
    *,
    preset: str,
    code: str,
    stdin: str | None,
    events: Iterable[TraceEvent],
    created_at: str,
) -> dict[str, Any]:
    frames: list[Any] = []
    terminal: TraceEvent | None = None
    for event in events:
        if isinstance(event, ExecutionSnapshot):
            frames.append(_wire(event))
        else:
            terminal = event
    if not isinstance(terminal, CompletedEvent):
        ended = terminal.event if terminal is not None else "no terminal event"
        raise RecordingRefused(f"the trace ended with {ended}, not completed")
    if not frames:
        raise RecordingRefused("the trace completed without a single step")
    return {
        "format": RECORDING_FORMAT,
        "version": RECORDING_VERSION,
        "schema_version": SCHEMA_VERSION,
        "created_at": created_at,
        "sources": [{"name": RECORDING_SOURCE_NAME, "code": code}],
        "stdin": stdin,
        "preset_id": preset,
        "trace_mode": TRACE_MODE,
        "window": None,
        "status": "completed",
        "frames": frames,
        "terminal": _wire(terminal),
    }


def serialize(recording: Mapping[str, Any]) -> str:
    return json.dumps(recording, separators=(",", ":"), ensure_ascii=False) + "\n"


def created_at_from(environ: Mapping[str, str], now: Callable[[], datetime]) -> str:
    epoch = environ.get("SOURCE_DATE_EPOCH")
    moment = datetime.fromtimestamp(int(epoch), UTC) if epoch else now().astimezone(UTC)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def tracing_environment(environ: Mapping[str, str]) -> dict[str, str]:
    """Only what finding gcc, gdb and prlimit needs: gdb hands its environment to the
    program, and with ASLR off the environment's size decides where the stack starts."""
    return {"PATH": environ.get("PATH", os.defpath), "LC_ALL": "C"}


@contextmanager
def fixed_environment(environment: Mapping[str, str]) -> Iterator[None]:
    """Run the block with exactly ``environment`` as the process environment."""
    saved = dict(os.environ)
    os.environ.clear()
    os.environ.update(environment)
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(saved)


def generate(presets_dir: Path, out_dir: Path, trace: Tracer, created_at: str) -> list[Summary]:
    sources = sorted(p for p in presets_dir.glob("*.c") if p.is_file())
    if not sources:
        # Every recording would count as an orphan and be deleted.
        raise NoPresetSources(f"no preset sources (*.c) in {presets_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)
    summaries = [_generate_one(source, out_dir, trace, created_at) for source in sources]
    wanted = {f"{preset_id(source)}{RECORDING_SUFFIX}" for source in sources}
    for stale in out_dir.glob(f"*{RECORDING_SUFFIX}"):
        if stale.name not in wanted:
            stale.unlink()
    return summaries


def _generate_one(source: Path, out_dir: Path, trace: Tracer, created_at: str) -> Summary:
    preset = preset_id(source)
    code = source.read_text(encoding="utf-8")
    stdin = preset_stdin(source)
    try:
        recording = build_recording(
            preset=preset,
            code=code,
            stdin=stdin,
            events=trace(code, stdin),
            created_at=created_at,
        )
    except RecordingRefused as refused:
        return Summary(preset, 0, 0, 0, str(refused))
    target = out_dir / f"{preset}{RECORDING_SUFFIX}"
    previous = target.read_bytes() if target.is_file() else None
    data = _keeping_previous_stamp(recording, previous)
    if data != previous:
        target.write_bytes(data)
    return Summary(
        preset=preset,
        steps=len(recording["frames"]),
        raw_bytes=len(data),
        gzip_bytes=len(gzip.compress(data, mtime=0)),
        error=None,
    )


def _keeping_previous_stamp(recording: Mapping[str, Any], previous: bytes | None) -> bytes:
    """The recording's bytes, under the previous file's ``created_at`` when nothing else
    changed. The epoch moves with every preset commit, so without this a re-run would
    restamp every unchanged recording."""
    data = serialize(recording).encode("utf-8")
    if previous is None or previous == data:
        return data
    stamp = _created_at_of(previous)
    if stamp is None:
        return data
    kept = serialize({**recording, "created_at": stamp}).encode("utf-8")
    return kept if kept == previous else data


def _created_at_of(previous: bytes) -> str | None:
    try:
        parsed = json.loads(previous)
    except (json.JSONDecodeError, UnicodeDecodeError):
        # Not a recording: there is no stamp to keep, and the new recording replaces it.
        return None
    stamp = parsed.get("created_at") if isinstance(parsed, dict) else None
    return stamp if isinstance(stamp, str) else None


def _kib(size: int) -> str:
    return f"{size / 1024:,.1f}"


def render_table(summaries: Sequence[Summary]) -> str:
    rows = [f"{'preset':<22} {'steps':>6} {'raw KiB':>10} {'gzip KiB':>9}"]
    for s in summaries:
        if s.error is not None:
            rows.append(f"{s.preset:<22} FAILED: {s.error}")
        else:
            row = f"{s.preset:<22} {s.steps:>6} {_kib(s.raw_bytes):>10} {_kib(s.gzip_bytes):>9}"
            rows.append(row)
    done = [s for s in summaries if s.error is None]
    raw = sum(s.raw_bytes for s in done)
    packed = sum(s.gzip_bytes for s in done)
    steps = sum(s.steps for s in done)
    rows.append(f"{f'total ({len(done)} files)':<22} {steps:>6} {_kib(raw):>10} {_kib(packed):>9}")
    return "\n".join(rows)


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 2:
        sys.stderr.write(f"usage: {Path(sys.argv[0]).name} PRESETS_DIR OUT_DIR\n")
        return 2
    presets_dir, out_dir = Path(args[0]), Path(args[1])
    created_at = created_at_from(os.environ, lambda: datetime.now(UTC))
    with (
        tempfile.TemporaryDirectory(prefix="tracelab-recordings-") as workspace,
        fixed_environment(tracing_environment(os.environ)),
    ):
        engine = TraceEngine(Settings(workspace_root=Path(workspace)))
        try:
            summaries = generate(
                presets_dir,
                out_dir,
                lambda code, stdin: engine.run(code, stdin, TRACE_MODE),
                created_at,
            )
        except NoPresetSources as missing:
            sys.stderr.write(f"{missing}\n")
            return 2
    print(render_table(summaries))
    return 1 if any(s.error is not None for s in summaries) else 0


if __name__ == "__main__":
    raise SystemExit(main())
