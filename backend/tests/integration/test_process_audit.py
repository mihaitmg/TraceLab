"""The leak checks themselves: orphans are adopted, live ones reported, dead ones reaped."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from .conftest import is_child_subreaper, live_children

if sys.platform != "linux":
    pytest.skip("Linux /proc and prctl required", allow_module_level=True)

pytestmark = pytest.mark.integration


def _orphan(seconds: float) -> int:
    """Start ``sleep`` through a shell that exits at once, orphaning it; its pid."""
    out = subprocess.run(
        ["sh", "-c", f"sleep {seconds} >/dev/null 2>&1 & echo $!"],
        check=True,
        capture_output=True,
        text=True,
    )
    return int(out.stdout)


def _state(pid: int) -> str | None:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except OSError:
        return None


def _wait_for(predicate: Callable[[], bool], timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.02)
    raise AssertionError("condition not reached in time")


def test_this_process_adopts_orphans() -> None:
    assert is_child_subreaper()


def test_a_live_orphan_is_reported_whatever_the_pid_of_this_process() -> None:
    pid = _orphan(30)
    try:
        assert pid in live_children()
    finally:
        os.kill(pid, signal.SIGKILL)
    # A killed process turns into a zombie a moment later: the next check reaps it.
    _wait_for(lambda: pid not in live_children() and _state(pid) is None)


def test_a_dead_orphan_is_reaped_and_not_reported() -> None:
    pid = _orphan(0.2)
    _wait_for(lambda: _state(pid) in {"Z", None})
    assert pid not in live_children()
    assert _state(pid) is None, "the dead orphan was not reaped"
