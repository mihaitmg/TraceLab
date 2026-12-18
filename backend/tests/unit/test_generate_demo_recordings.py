"""The static demo's recording generator: format-v1 envelopes from real trace events."""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType

import pytest

from tracelab.contracts.snapshot import (
    SCHEMA_VERSION,
    CompileErrorEvent,
    CompletedEvent,
    ErrorEvent,
    ExecutionSnapshot,
    TraceEvent,
)

SCRIPT = Path(__file__).parents[2] / "scripts" / "generate_demo_recordings.py"
CREATED_AT = "2026-12-06T00:00:00.000Z"
CODE = '#include <stdio.h>\nint main(void) { puts("∞"); return 0; }\n'


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("generate_demo_recordings", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # @dataclass resolves annotations through sys.modules while the class is created.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


gen = _load_script()


def _snapshot(step: int, line: int = 2) -> ExecutionSnapshot:
    return ExecutionSnapshot(
        step=step,
        line=line,
        source_file="target.c",
        call_stack=["main"],
        stdout_delta="∞\n" if step == 1 else None,
    )


def _completed_trace(steps: int = 2) -> list[TraceEvent]:
    events: list[TraceEvent] = [_snapshot(step) for step in range(1, steps + 1)]
    events.append(CompletedEvent(total_steps=steps, exit_code=0))
    return events


def _build(events: Iterable[TraceEvent], stdin: str | None = None) -> dict[str, object]:
    recording: dict[str, object] = gen.build_recording(
        preset="hello-world", code=CODE, stdin=stdin, events=events, created_at=CREATED_AT
    )
    return recording


def test_preset_id_maps_file_stem_to_frontend_id() -> None:
    assert gen.preset_id(Path("avl_rotations.c")) == "avl-rotations"
    assert gen.preset_id(Path("/presets/showcase_demo.c")) == "showcase-demo"
    assert gen.preset_id(Path("quicksort.c")) == "quicksort"


def test_preset_stdin_reads_sidecar_file(tmp_path: Path) -> None:
    with_input = tmp_path / "echo_lines.c"
    with_input.write_text(CODE)
    (tmp_path / "echo_lines.stdin").write_text("3\n1 2 3\n")
    without_input = tmp_path / "quicksort.c"
    without_input.write_text(CODE)

    assert gen.preset_stdin(with_input) == "3\n1 2 3\n"
    assert gen.preset_stdin(without_input) is None


def test_build_recording_envelope_matches_format_v1() -> None:
    recording = _build(_completed_trace(), stdin="42\n")

    assert list(recording) == [
        "format",
        "version",
        "schema_version",
        "created_at",
        "sources",
        "stdin",
        "preset_id",
        "trace_mode",
        "window",
        "status",
        "frames",
        "terminal",
    ]
    assert recording["format"] == "tracelab.recording"
    assert recording["version"] == 1
    assert recording["schema_version"] == SCHEMA_VERSION
    assert recording["created_at"] == CREATED_AT
    assert recording["sources"] == [{"name": gen.RECORDING_SOURCE_NAME, "code": CODE}]
    assert gen.RECORDING_SOURCE_NAME == "main.c"
    assert recording["stdin"] == "42\n"
    assert recording["preset_id"] == "hello-world"
    assert recording["trace_mode"] == "into"
    assert recording["window"] is None  # every preset is recorded whole
    assert recording["status"] == "completed"


def test_build_recording_frames_are_wire_json() -> None:
    events = _completed_trace(steps=3)
    recording = _build(events)

    assert recording["frames"] == [json.loads(e.model_dump_json()) for e in events[:3]]
    assert recording["terminal"] == json.loads(events[3].model_dump_json())


@pytest.mark.parametrize(
    "events",
    [
        pytest.param([CompileErrorEvent(stderr="main.c:1: error")], id="compile-error"),
        pytest.param([_snapshot(1), ErrorEvent(error_type="timeout", detail="slow")], id="error"),
        pytest.param([CompletedEvent(total_steps=0, exit_code=0)], id="no-snapshots"),
        pytest.param([_snapshot(1)], id="no-terminal"),
    ],
)
def test_build_recording_refuses_unfinished_traces(events: list[TraceEvent]) -> None:
    with pytest.raises(gen.RecordingRefused):
        _build(events)


def test_serialize_is_compact_and_keeps_unicode() -> None:
    text = gen.serialize(_build(_completed_trace()))

    assert text.endswith("}\n")
    assert "∞" in text
    assert "\\u221e" not in text
    assert ", " not in text
    assert '": ' not in text
    assert json.loads(text)["preset_id"] == "hello-world"


def test_created_at_uses_source_date_epoch() -> None:
    def never() -> datetime:
        raise AssertionError("the clock must not be read")

    assert gen.created_at_from({"SOURCE_DATE_EPOCH": "0"}, never) == "1970-01-01T00:00:00.000Z"
    assert (
        gen.created_at_from({"SOURCE_DATE_EPOCH": "1796515200"}, never)
        == "2026-12-06T00:00:00.000Z"
    )


def test_created_at_falls_back_to_the_clock_in_utc() -> None:
    def now() -> datetime:
        return datetime(2026, 12, 6, 13, 4, 5, 678_000, tzinfo=UTC)

    assert gen.created_at_from({}, now) == "2026-12-06T13:04:05.000Z"


class FakeTracer:
    """Replays canned events per source and records what it was asked to trace."""

    def __init__(self, failing: frozenset[str] = frozenset()) -> None:
        self.failing = failing
        self.calls: list[tuple[str, str | None]] = []

    def __call__(self, code: str, stdin: str | None) -> Iterable[TraceEvent]:
        self.calls.append((code, stdin))
        if code in self.failing:
            return [CompileErrorEvent(stderr="main.c:1: error: expected ';'")]
        return _completed_trace(steps=code.count("\n"))


def test_generate_writes_one_file_per_preset_and_removes_orphans(tmp_path: Path) -> None:
    presets = tmp_path / "presets"
    presets.mkdir()
    (presets / "avl_rotations.c").write_text("a\nb\nc\n")
    (presets / "echo_lines.c").write_text("x\ny\n")
    (presets / "echo_lines.stdin").write_text("7\n")
    out = tmp_path / "recordings"
    out.mkdir()
    (out / "removed-preset.tracelab.json").write_text("{}")
    (out / "notes.txt").write_text("kept")
    tracer = FakeTracer()

    summaries = gen.generate(presets, out, tracer, CREATED_AT)

    assert sorted(p.name for p in out.iterdir()) == [
        "avl-rotations.tracelab.json",
        "echo-lines.tracelab.json",
        "notes.txt",
    ]
    assert sorted(tracer.calls) == [("a\nb\nc\n", None), ("x\ny\n", "7\n")]
    by_id = {s.preset: s for s in summaries}
    assert set(by_id) == {"avl-rotations", "echo-lines"}
    avl = by_id["avl-rotations"]
    assert (avl.steps, avl.error) == (3, None)
    written = (out / "avl-rotations.tracelab.json").read_bytes()
    assert avl.raw_bytes == len(written)
    assert 0 < avl.gzip_bytes < avl.raw_bytes
    recording = json.loads(written)
    assert recording["preset_id"] == "avl-rotations"
    assert recording["created_at"] == CREATED_AT
    assert json.loads((out / "echo-lines.tracelab.json").read_text())["stdin"] == "7\n"


def test_generate_keeps_previous_file_when_a_preset_fails(tmp_path: Path) -> None:
    presets = tmp_path / "presets"
    presets.mkdir()
    (presets / "broken.c").write_text("broken\n")
    (presets / "quicksort.c").write_text("q\n")
    out = tmp_path / "recordings"
    out.mkdir()
    previous = '{"previous":true}\n'
    (out / "broken.tracelab.json").write_text(previous)

    summaries = gen.generate(presets, out, FakeTracer(frozenset({"broken\n"})), CREATED_AT)

    assert (out / "broken.tracelab.json").read_text() == previous
    assert (out / "quicksort.tracelab.json").exists()
    broken = next(s for s in summaries if s.preset == "broken")
    assert broken.error is not None
    assert "compile_error" in broken.error
    assert next(s for s in summaries if s.preset == "quicksort").error is None


@pytest.mark.parametrize("missing", [False, True], ids=["empty", "missing"])
def test_generate_refuses_a_presets_dir_without_sources_and_deletes_nothing(
    tmp_path: Path, missing: bool
) -> None:
    presets = tmp_path / "presets"
    if not missing:
        presets.mkdir()
    out = tmp_path / "recordings"
    out.mkdir()
    (out / "quicksort.tracelab.json").write_text("{}")
    tracer = FakeTracer()

    with pytest.raises(gen.NoPresetSources, match=str(presets)):
        gen.generate(presets, out, tracer, CREATED_AT)

    assert [p.name for p in out.iterdir()] == ["quicksort.tracelab.json"]
    assert tracer.calls == []


def test_main_exits_non_zero_on_a_presets_dir_without_sources(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "recordings"
    out.mkdir()
    (out / "quicksort.tracelab.json").write_text("{}")

    status = gen.main([str(tmp_path / "typo"), str(out)])

    assert status == 2
    assert "no preset sources" in capsys.readouterr().err
    assert (out / "quicksort.tracelab.json").read_text() == "{}"


LATER = "2026-12-07T08:30:00.000Z"


def _presets_with(tmp_path: Path, code: str) -> Path:
    presets = tmp_path / "presets"
    presets.mkdir(exist_ok=True)
    (presets / "quicksort.c").write_text(code)
    return presets


def test_generate_leaves_an_unchanged_recording_and_its_stamp_alone(tmp_path: Path) -> None:
    # The epoch moves whenever any preset is committed; an unchanged trace must not churn.
    presets = _presets_with(tmp_path, "q\nr\n")
    out = tmp_path / "recordings"
    gen.generate(presets, out, FakeTracer(), CREATED_AT)
    first = (out / "quicksort.tracelab.json").read_bytes()

    summaries = gen.generate(presets, out, FakeTracer(), LATER)

    assert (out / "quicksort.tracelab.json").read_bytes() == first
    assert json.loads(first)["created_at"] == CREATED_AT
    quicksort = summaries[0]
    assert (quicksort.steps, quicksort.raw_bytes, quicksort.error) == (2, len(first), None)


def test_generate_restamps_a_recording_whose_trace_changed(tmp_path: Path) -> None:
    out = tmp_path / "recordings"
    gen.generate(_presets_with(tmp_path, "q\nr\n"), out, FakeTracer(), CREATED_AT)

    gen.generate(_presets_with(tmp_path, "q\nr\ns\n"), out, FakeTracer(), LATER)

    recording = json.loads((out / "quicksort.tracelab.json").read_text())
    assert recording["created_at"] == LATER
    assert recording["sources"][0]["code"] == "q\nr\ns\n"
    assert len(recording["frames"]) == 3


@pytest.mark.parametrize(
    "previous",
    [
        pytest.param(b"not json", id="not-json"),
        pytest.param(b"\xff\xfe{", id="not-utf8"),
        pytest.param(b"[]\n", id="not-an-object"),
        pytest.param(b'{"created_at":42}\n', id="stamp-not-a-string"),
    ],
)
def test_generate_replaces_a_previous_file_that_is_not_a_recording(
    tmp_path: Path, previous: bytes
) -> None:
    out = tmp_path / "recordings"
    out.mkdir()
    (out / "quicksort.tracelab.json").write_bytes(previous)

    gen.generate(_presets_with(tmp_path, "q\n"), out, FakeTracer(), LATER)

    assert json.loads((out / "quicksort.tracelab.json").read_text())["created_at"] == LATER


def test_tracing_environment_keeps_only_the_tool_path() -> None:
    shell = {"PATH": "/usr/local/bin:/usr/bin", "HOME": "/home/dev", "OLDPWD": "/somewhere"}

    assert gen.tracing_environment(shell) == {"PATH": "/usr/local/bin:/usr/bin", "LC_ALL": "C"}


def test_fixed_environment_swaps_and_restores_the_process_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TRACELAB_GENERATOR_PROBE", "shell value")

    with gen.fixed_environment({"PATH": "/usr/bin", "LC_ALL": "C"}):
        assert dict(os.environ) == {"PATH": "/usr/bin", "LC_ALL": "C"}

    assert os.environ["TRACELAB_GENERATOR_PROBE"] == "shell value"


def test_generate_reads_only_preset_files(tmp_path: Path) -> None:
    """A directory named like a source (``old.c/``) is no preset to trace."""
    presets = tmp_path / "presets"
    presets.mkdir()
    (presets / "quicksort.c").write_text("q\n")
    (presets / "old.c").mkdir()
    tracer = FakeTracer()
    summaries = gen.generate(presets, tmp_path / "recordings", tracer, CREATED_AT)
    assert [s.preset for s in summaries] == ["quicksort"]
    assert tracer.calls == [("q\n", None)]
