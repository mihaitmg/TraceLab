"""Frames read by the in-GDB extension: live caller values, one command per stop."""

from __future__ import annotations

from pathlib import Path

import pytest

from tracelab.config import Settings

from .conftest import TraceRun, fixture_source, run_trace

pytestmark = pytest.mark.integration


def _caller_value(run: TraceRun, func: str, line: int, caller: str, name: str) -> str | None:
    for (step_func, step_line), frame in zip(run.steps, run.frames, strict=True):
        if (step_func, step_line) == (func, line):
            for scope in frame.callers:
                if scope.func == caller:
                    return next(v.value for v in scope.variables if v.name == name)
    raise AssertionError(f"no stop at {func}:{line} with caller {caller}")


def test_out_param_caller_values_are_live(settings: Settings) -> None:
    code = fixture_source("out_params.c")
    live = run_trace(code, settings)
    assert live.error is None
    # After ``*a = *b`` (line 6 is next), main's x is already 2.
    assert _caller_value(live, "swap", 6, "main", "x") == "2"


def test_caller_local_written_through_an_alias_updates(settings: Settings) -> None:
    code = fixture_source("caller_written_through_alias.c")
    live = run_trace(code, settings)
    assert live.error is None
    line = next(n for n, text in enumerate(code.splitlines(), 1) if 'printf("after' in text)
    assert _caller_value(live, "bump", line, "main", "total") == "5"


RECURSION = """\
int depth(int n) {
    if (n == 0) {
        return 0;
    }
    return 1 + depth(n - 1);
}
int main(void) {
    return depth(39) - 39;
}
"""


def test_deep_recursion_is_read_in_one_command(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from tracelab.gdb.mi_transport import MiTransport

    sent: list[str] = []
    original = MiTransport.send_many

    def spy(self: MiTransport, commands: list[str], timeout: float) -> list[int]:
        batch = list(commands)
        sent.extend(batch)
        return original(self, batch, timeout)

    monkeypatch.setattr(MiTransport, "send_many", spy)
    run = run_trace(RECURSION, settings)
    assert run.error is None
    deepest = max(run.frames, key=lambda f: f.depth)
    assert deepest.depth == 40
    assert len(deepest.callers) == 40
    assert [c.func for c in deepest.callers].count("depth") == 39
    assert sum(1 for c in sent if c.startswith("-tracelab-frames")) == len(run.frames)
    # The stepper's own ``-stack-list-frames 1 1`` (the return site) is not a frame read.
    assert "-stack-list-frames" not in sent
    assert not any(c.startswith("-stack-list-variables") for c in sent)
