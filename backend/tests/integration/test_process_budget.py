"""Concurrent sessions share one UID, so one RLIMIT_NPROC count: none may starve another."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from tracelab.config import Settings

from .conftest import fixture_source, run_trace

pytestmark = pytest.mark.integration


def test_every_concurrent_session_gets_its_threads(settings: Settings) -> None:
    # Room for any GDB build: one with Guile runs up to 24 tasks (GC markers scale with the
    # CPUs), the image's runs 9, which is what the default reserve is sized for.
    settings = settings.model_copy(update={"session_task_reserve": 64})
    sessions = settings.max_concurrent_sessions
    code = fixture_source("concurrent_threads.c")
    with ThreadPoolExecutor(sessions) as pool:
        runs = list(pool.map(lambda _: run_trace(code, settings, mode="over"), range(sessions)))
    assert [run.error for run in runs] == [None] * sessions
    assert [run.output for run in runs] == ["started 20\n"] * sessions
