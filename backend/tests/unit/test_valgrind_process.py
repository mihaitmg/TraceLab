"""Shared Valgrind process helpers: capped reads, log cleaning, signals, execution."""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

import pytest

from tracelab.sandbox.limits import ProcessLimits, apply_limits
from tracelab.valgrind import process
from tracelab.valgrind.process import (
    TRUNCATION_MARKER,
    ValgrindRun,
    clean_valgrind_log,
    program_stderr,
    read_capped,
    run_valgrind,
    signal_name,
)

HOST_CACHE_NOISE = (
    "warning: L3 cache found",
    "warning: specified LL cache",
    "warning: simulated LL cache",
)


def test_read_capped_marks_truncation(tmp_path: Path) -> None:
    path = tmp_path / "out.txt"
    path.write_bytes(b"abcdef")
    assert read_capped(path, 10) == "abcdef"
    assert read_capped(path, 6) == "abcdef"
    assert read_capped(path, 3) == "abc" + TRUNCATION_MARKER
    assert read_capped(tmp_path / "missing", 3) == ""
    path.write_bytes(b"\xff\xfeok")
    assert read_capped(path, 10).endswith("ok")


def test_clean_log_strips_pid_workdir_and_prefixes(tmp_path: Path) -> None:
    raw = (
        f"==7== Warning: noted but unhandled ioctl in {tmp_path}/target\n"
        f"==7== xtree memory report: {tmp_path}/xtmemory.kcg\n"
    )
    assert (
        clean_valgrind_log(raw, tmp_path, drop_prefixes=("xtree memory report:",))
        == "Warning: noted but unhandled ioctl in target"
    )
    assert "xtree memory report: xtmemory.kcg" in clean_valgrind_log(raw, tmp_path)


def test_clean_log_strips_the_bare_workdir(tmp_path: Path) -> None:
    raw = f"==7== Warning: cannot read directory {tmp_path}\n"
    assert clean_valgrind_log(raw, tmp_path) == "Warning: cannot read directory ."


def test_profile_log_drops_host_cache_detection(tmp_path: Path) -> None:
    raw = (
        "--9-- warning: L3 cache found, using its data for the LL simulation.\n"
        "--9-- warning: specified LL cache: line_size 64  assoc 16  total_size 8,388,608\n"
        "--9-- warning: simulated LL cache: line_size 64  assoc 12  total_size 37,748,736\n"
    )
    assert clean_valgrind_log(raw, tmp_path, drop_prefixes=HOST_CACHE_NOISE) == ""


def test_signal_name_known_and_unknown_number() -> None:
    assert signal_name(-9) == "SIGKILL"
    assert signal_name(-99) == "SIG99"


def _run(tmp_path: Path, script: str, timeout: float) -> tuple[float, ValgrindRun]:
    started = time.monotonic()
    run = run_valgrind(
        [sys.executable, "-c", script],
        tmp_path,
        None,
        tmp_path / "out.txt",
        tmp_path / "err.txt",
        timeout=timeout,
    )
    return time.monotonic() - started, run


def test_run_valgrind_reports_exit_code_and_output(tmp_path: Path) -> None:
    (tmp_path / "in.txt").write_text("hello")
    run = run_valgrind(
        [sys.executable, "-c", "import sys; print(sys.stdin.read()); sys.exit(3)"],
        tmp_path,
        tmp_path / "in.txt",
        tmp_path / "out.txt",
        tmp_path / "err.txt",
        timeout=10,
    )
    assert (run.timed_out, run.exit_code, run.signal) == (False, 3, None)
    assert (tmp_path / "out.txt").read_text().strip() == "hello"


def test_run_valgrind_passes_the_given_environment(tmp_path: Path) -> None:
    script = "import os; print(os.environ.get('PROBE'), 'HOME' in os.environ)"
    run = run_valgrind(
        [sys.executable, "-c", script],
        tmp_path,
        None,
        tmp_path / "out.txt",
        tmp_path / "err.txt",
        timeout=10,
        env={"PROBE": "seen"},
    )
    assert run.exit_code == 0
    assert (tmp_path / "out.txt").read_text().strip() == "seen False"


def test_run_valgrind_reports_a_signal(tmp_path: Path) -> None:
    _, run = _run(tmp_path, "import os, signal; os.kill(os.getpid(), signal.SIGABRT)", 10)
    assert run == ValgrindRun(timed_out=False, exit_code=None, signal="SIGABRT")


def test_run_valgrind_stops_on_timeout(tmp_path: Path) -> None:
    elapsed, run = _run(tmp_path, "import time; time.sleep(30)", 0.3)
    assert run == ValgrindRun(timed_out=True, exit_code=None, signal=None)
    assert elapsed < 5


def test_program_stderr_drops_valgrind_debug_lines() -> None:
    raw = (
        "before\n"
        "--12:0: aspacem <<< SHOW_SEGMENTS: out_of_memory (59 segments)\n"
        "--12:0: aspacem (1,52,4) /tmp/ws/profile-x/target\n"
        "--12-- not a debug line\n"
        "after\n"
    )
    assert program_stderr(raw) == "before\n--12-- not a debug line\nafter\n"
    assert program_stderr("no newline") == "no newline"


def test_run_valgrind_stops_when_cancelled(tmp_path: Path) -> None:
    script = (
        "import os, pathlib, time; pathlib.Path('pid').write_text(str(os.getpid())); time.sleep(30)"
    )
    cancel = threading.Event()
    timer = threading.Timer(0.3, cancel.set)
    started = time.monotonic()
    timer.start()
    try:
        run = run_valgrind(
            [sys.executable, "-c", script],
            tmp_path,
            None,
            tmp_path / "out.txt",
            tmp_path / "err.txt",
            timeout=30,
            grace=10,
            cancel_event=cancel,
        )
    finally:
        timer.cancel()
    assert run == ValgrindRun(timed_out=False, exit_code=None, signal=None, cancelled=True)
    # The cancel grace is short, never the tool's dump grace.
    assert time.monotonic() - started < 5
    pid = int((tmp_path / "pid").read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_run_valgrind_cancelled_before_start_returns_at_once(tmp_path: Path) -> None:
    cancel = threading.Event()
    cancel.set()
    started = time.monotonic()
    run = run_valgrind(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        tmp_path,
        None,
        tmp_path / "out.txt",
        tmp_path / "err.txt",
        timeout=30,
        cancel_event=cancel,
    )
    assert run.cancelled is True
    assert time.monotonic() - started < 5


FSIZE_PROBE = (
    "import resource, time; time.sleep(0.3); print(resource.getrlimit(resource.RLIMIT_FSIZE)[0])"
)
FSIZE = 12_345_678


@pytest.mark.parametrize("available", [True, False])
def test_run_valgrind_applies_the_limits_with_or_without_prlimit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, available: bool
) -> None:
    monkeypatch.setattr(process, "prlimit_available", lambda: available)
    applied: list[int] = []

    def spy_apply(pid: int, limits: ProcessLimits) -> None:
        applied.append(pid)
        apply_limits(pid, limits)

    monkeypatch.setattr(process, "apply_limits", spy_apply)
    run = run_valgrind(
        [sys.executable, "-c", FSIZE_PROBE],
        tmp_path,
        None,
        tmp_path / "out.txt",
        tmp_path / "err.txt",
        timeout=10,
        limits=ProcessLimits(max_file_bytes=FSIZE),
    )
    assert run.exit_code == 0, (tmp_path / "err.txt").read_text()
    assert (tmp_path / "out.txt").read_text().strip() == str(FSIZE)
    assert bool(applied) is not available
