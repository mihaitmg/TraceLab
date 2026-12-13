"""Shared Valgrind process helpers: capped reads, log cleaning, signals, execution."""

from __future__ import annotations

import sys
import time
from pathlib import Path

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
