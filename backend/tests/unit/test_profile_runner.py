"""Callgrind command line, dump reading and outcome mapping (no valgrind needed)."""

from __future__ import annotations

import platform
import threading
from pathlib import Path

import pytest

from tracelab.config import Settings
from tracelab.valgrind import profile_runner
from tracelab.valgrind.process import (
    VALGRIND_OUT_OF_MEMORY,
    ValgrindRun,
    read_whole_lines,
    valgrind_limits,
)
from tracelab.valgrind.profile_runner import (
    ARM64_OUT_OF_MEMORY_HINT,
    BIND_NOW_ENV,
    CACHE_FLAGS,
    CALLGRIND_FLAGS,
    CANCELLED,
    OUT_OF_MEMORY,
    call_graph_reliable,
    callgrind_argv,
    callgrind_env,
)


def _argv(simulate_cache: bool) -> list[str]:
    return callgrind_argv(
        Path("/w/target"),
        Path("/w/callgrind.out"),
        Path("/w/callgrind.log"),
        simulate_cache=simulate_cache,
    )


def test_argv_is_valgrind_alone_and_geometry_fixed() -> None:
    for simulate in (False, True):
        argv = _argv(simulate)
        # run_valgrind owns the limits: the command line is Valgrind's alone.
        assert argv[0] == "valgrind"
        start = argv.index("valgrind")
        assert argv[start + 1 : start + 1 + len(CALLGRIND_FLAGS)] == list(CALLGRIND_FLAGS)
        assert all((flag in argv) is simulate for flag in CACHE_FLAGS)
        assert argv[-3:] == [
            "--callgrind-out-file=/w/callgrind.out",
            "--log-file=/w/callgrind.log",
            "/w/target",
        ]
    assert "--I1=32768,8,64" in CACHE_FLAGS
    assert "--LL=8388608,16,64" in CACHE_FLAGS


def test_collection_is_scoped_to_main_with_separated_recursion() -> None:
    assert "--toggle-collect=main" in CALLGRIND_FLAGS
    assert "--separate-recs=2" in CALLGRIND_FLAGS


def test_capped_profile_read_drops_the_cut_line(tmp_path: Path) -> None:
    path = tmp_path / "callgrind.out"
    path.write_text("events: Ir\n16 123456\n17 9\n")
    assert read_whole_lines(path, 1 << 10) == "events: Ir\n16 123456\n17 9\n"
    assert read_whole_lines(path, 16) == "events: Ir\n"
    assert read_whole_lines(tmp_path / "missing", 16) == ""


def test_profile_cut_at_exactly_the_limit_drops_the_unterminated_line(tmp_path: Path) -> None:
    # The file-size limit stops the dump at exactly `limit` bytes, and SIGKILL can stop it
    # mid-line: neither leaves a truncation marker, but the last line is still cut.
    path = tmp_path / "callgrind.out"
    path.write_bytes(b"fn=main\n16 1234")
    assert read_whole_lines(path, len(b"fn=main\n16 1234")) == "fn=main\n"
    assert read_whole_lines(path, 1 << 10) == "fn=main\n"


def test_call_graph_is_unreliable_only_on_arm64() -> None:
    assert call_graph_reliable("x86_64")
    assert call_graph_reliable("AMD64")
    assert not call_graph_reliable("aarch64")
    assert not call_graph_reliable("arm64")


def _out_of_memory_run(workdir: Path, machine: str, monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(argv: list[str], cwd: Path, *_: object, **__: object) -> ValgrindRun:
        (cwd / "callgrind.log").write_text(
            f"==7== \n==7==     {VALGRIND_OUT_OF_MEMORY}: \n==7==   {cwd}/target\n"
        )
        (cwd / "stderr.txt").write_text(f"--7:0: aspacem (1,52,4) {cwd}/target\nown\n")
        return ValgrindRun(timed_out=False, exit_code=1, signal=None)

    monkeypatch.setattr(profile_runner, "run_valgrind", fake_run)
    monkeypatch.setattr(platform, "machine", lambda: machine)


@pytest.mark.parametrize(
    ("machine", "hint"), [("x86_64", ""), ("aarch64", ARM64_OUT_OF_MEMORY_HINT)]
)
def test_out_of_memory_is_an_error_without_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, machine: str, hint: str
) -> None:
    _out_of_memory_run(tmp_path, machine, monkeypatch)
    result = profile_runner._execute(
        tmp_path / "target", tmp_path, None, Settings(), simulate_cache=False, bind_now=True
    )
    assert result.status == "error"
    assert result.detail == OUT_OF_MEMORY + hint
    assert result.exit_code is None
    assert result.call_graph_reliable is (machine == "x86_64")
    assert result.totals.ir == 0
    assert result.stderr == "own\n"
    assert str(tmp_path) not in result.log
    assert VALGRIND_OUT_OF_MEMORY in result.log


@pytest.mark.parametrize("inherited", [None, "1", "0"])
def test_bind_now_env_is_set_or_removed(
    monkeypatch: pytest.MonkeyPatch, inherited: str | None
) -> None:
    monkeypatch.setenv("TRACELAB_PROBE", "kept")
    if inherited is None:
        monkeypatch.delenv(BIND_NOW_ENV, raising=False)
    else:
        monkeypatch.setenv(BIND_NOW_ENV, inherited)
    on, off = callgrind_env(bind_now=True), callgrind_env(bind_now=False)
    assert on[BIND_NOW_ENV] == "1"
    assert BIND_NOW_ENV not in off
    assert on["TRACELAB_PROBE"] == off["TRACELAB_PROBE"] == "kept"


@pytest.mark.parametrize("bind_now", [True, False])
def test_execute_passes_the_bind_now_env_to_valgrind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bind_now: bool
) -> None:
    seen: list[dict[str, str] | None] = []

    def fake_run(argv: list[str], cwd: Path, *_: object, **kwargs: object) -> ValgrindRun:
        seen.append(kwargs.get("env"))  # type: ignore[arg-type]
        return ValgrindRun(timed_out=False, exit_code=0, signal=None)

    monkeypatch.setattr(profile_runner, "run_valgrind", fake_run)
    result = profile_runner._execute(
        tmp_path / "target", tmp_path, None, Settings(), simulate_cache=False, bind_now=bind_now
    )
    assert result.bind_now is bind_now
    [env] = seen
    assert env is not None
    assert (env.get(BIND_NOW_ENV) == "1") is bind_now
    assert (BIND_NOW_ENV in env) is bind_now


def test_execute_passes_the_limits_and_the_cancel_event(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, object] = {}

    def fake_run(argv: list[str], cwd: Path, *_: object, **kwargs: object) -> ValgrindRun:
        seen.update(kwargs)
        return ValgrindRun(timed_out=False, exit_code=None, signal=None, cancelled=True)

    monkeypatch.setattr(profile_runner, "run_valgrind", fake_run)
    settings, cancel = Settings(), threading.Event()
    result = profile_runner._execute(
        tmp_path / "target",
        tmp_path,
        None,
        settings,
        simulate_cache=False,
        bind_now=True,
        cancel_event=cancel,
    )
    assert seen["limits"] == valgrind_limits(settings)
    assert seen["cancel_event"] is cancel
    assert (result.status, result.detail) == ("error", CANCELLED)


def test_cancelled_profile_never_compiles(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_compile(*_: object, **__: object) -> None:
        raise AssertionError("compiled after cancellation")

    monkeypatch.setattr(profile_runner, "compile_c", no_compile)
    cancel = threading.Event()
    cancel.set()
    result = profile_runner.run_callgrind(
        "int main(void) { return 0; }",
        None,
        False,
        Settings(workspace_root=tmp_path),
        False,
        cancel_event=cancel,
    )
    assert (result.status, result.detail, result.bind_now) == ("error", CANCELLED, False)
