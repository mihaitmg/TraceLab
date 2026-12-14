"""``run_in_slot``: the slot's cancel event reaches the job, a cancelled request stops
its worker before giving the slot back, and a shutdown refuses the job with a 503."""

from __future__ import annotations

import asyncio
import gc
import threading
import time

import pytest
from fastapi import HTTPException

from tracelab.api.offload import run_in_slot
from tracelab.api.services import Services
from tracelab.config import Settings
from tracelab.trace.registry import SessionRegistry

from .conftest import (
    EngineProbe,
    cannot_start_threads,
    fake_auditor,
    fake_engine_factory,
    fake_profiler,
    shut_down_after_claim,
)


@pytest.fixture
def services() -> Services:
    return Services(
        settings=Settings(),
        registry=SessionRegistry(1),
        engine_factory=fake_engine_factory(EngineProbe()),
        auditor=fake_auditor,
        profiler=fake_profiler,
    )


async def test_the_job_gets_the_slots_cancel_event(services: Services) -> None:
    seen: list[threading.Event] = []

    def job(value: int, *, cancel_event: threading.Event) -> int:
        seen.append(cancel_event)
        return value * 2

    assert await run_in_slot(services, "audit", job, 21) == 42
    [event] = seen
    assert not event.is_set()
    assert services.registry.active == 0


class _BlockingJob:
    """Runs until its cancel event is set, then lingers ``linger`` seconds."""

    def __init__(self, linger: float = 0.0) -> None:
        self.started = threading.Event()
        self.finished = threading.Event()
        self.linger = linger

    def __call__(self, *, cancel_event: threading.Event) -> str:
        self.started.set()
        if cancel_event.wait(10):
            time.sleep(self.linger)
        self.finished.set()
        return "done"


async def _start(services: Services, job: _BlockingJob) -> asyncio.Task[str]:
    task = asyncio.create_task(run_in_slot(services, "audit", job))
    assert await asyncio.to_thread(job.started.wait, 5)
    assert services.registry.active == 1
    return task


async def test_cancelled_request_stops_the_worker_before_releasing_the_slot(
    services: Services,
) -> None:
    job = _BlockingJob(linger=0.2)
    task = await _start(services, job)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    # The slot outlived the worker: it never counted fewer sessions than threads.
    assert job.finished.is_set()
    assert services.registry.active == 0


async def test_second_cancellation_releases_the_slot_and_still_raises(
    services: Services,
) -> None:
    job = _BlockingJob(linger=1.0)
    task = await _start(services, job)
    task.cancel()
    await asyncio.sleep(0.05)
    assert services.registry.active == 1
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert services.registry.active == 0
    assert await asyncio.to_thread(job.finished.wait, 5)


async def test_a_cancelled_job_that_fails_is_not_reported_unretrieved(
    services: Services,
) -> None:
    loop = asyncio.get_running_loop()
    reports: list[str] = []
    loop.set_exception_handler(lambda _loop, context: reports.append(context["message"]))
    started = threading.Event()

    def failing(*, cancel_event: threading.Event) -> None:
        started.set()
        cancel_event.wait(10)
        raise OSError("workspace gone")

    task = asyncio.create_task(run_in_slot(services, "audit", failing))
    assert await asyncio.to_thread(started.wait, 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    del task
    gc.collect()
    await asyncio.sleep(0)
    assert reports == []


def _job(*, cancel_event: threading.Event) -> str:
    return "done"


async def test_a_pool_closed_after_the_claim_is_a_503(
    services: Services, monkeypatch: pytest.MonkeyPatch
) -> None:
    shut_down_after_claim(services.registry, monkeypatch)
    with pytest.raises(HTTPException) as refused:
        await run_in_slot(services, "audit", _job)
    assert refused.value.status_code == 503
    assert refused.value.headers == {"Retry-After": "2"}
    assert services.registry.active == 0


async def test_a_queued_job_dropped_by_the_shutdown_is_a_503(services: Services) -> None:
    release = threading.Event()
    services.registry.executor.submit(release.wait, 10)  # keeps the only worker busy
    request = asyncio.create_task(run_in_slot(services, "audit", _job))
    while not services.registry.active:
        await asyncio.sleep(0)
    closing = asyncio.create_task(asyncio.to_thread(services.registry.shutdown))
    try:
        with pytest.raises(HTTPException) as refused:
            await asyncio.wait_for(request, 5)
    finally:
        release.set()
        await closing
    assert refused.value.status_code == 503
    assert services.registry.active == 0


async def test_a_jobs_own_runtime_error_is_not_mistaken_for_a_shutdown(
    services: Services,
) -> None:
    def failing(*, cancel_event: threading.Event) -> None:
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        await run_in_slot(services, "audit", failing)


async def test_a_worker_that_cannot_start_is_an_error_and_its_job_never_runs(
    services: Services,
) -> None:
    ran = threading.Event()

    def job(*, cancel_event: threading.Event) -> None:
        ran.set()

    with pytest.MonkeyPatch.context() as patch:
        cannot_start_threads(patch)
        with pytest.raises(RuntimeError, match="can't start new thread"):
            await run_in_slot(services, "audit", job)
    assert services.registry.active == 0
    # The pool queued the job before it failed: the next one must not run it too.
    assert await run_in_slot(services, "audit", _job) == "done"
    assert not ran.is_set()
