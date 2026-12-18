"""Session registry bounds and the sync-generator-to-async bridge."""

from __future__ import annotations

import asyncio
import contextlib
import gc
import threading
from collections.abc import Callable, Generator
from pathlib import Path

import pytest

from tracelab.config import Settings
from tracelab.contracts.protocol import TraceStartRequest
from tracelab.contracts.snapshot import CompletedEvent, TraceEvent
from tracelab.trace import runner as runner_module
from tracelab.trace.registry import ServerBusy, SessionRegistry
from tracelab.trace.runner import stream_trace

from .conftest import EngineProbe, cannot_start_threads, fake_engine_factory


def test_claims_are_bounded_and_released() -> None:
    registry = SessionRegistry(2)
    try:
        with registry.claim("trace") as a, registry.claim("audit") as b:
            assert a.id != b.id
            assert registry.active == 2
            assert {h.kind for h in registry.sessions()} == {"trace", "audit"}
            with pytest.raises(ServerBusy), registry.claim("trace"):
                pass
        assert registry.active == 0
        with registry.claim("trace"):
            assert registry.active == 1
    finally:
        registry.shutdown()


def test_slot_is_released_when_the_block_raises() -> None:
    registry = SessionRegistry(1)
    with pytest.raises(RuntimeError), registry.claim("trace"):
        raise RuntimeError("boom")
    assert registry.active == 0
    registry.shutdown()


def test_cancel_all_and_shutdown() -> None:
    registry = SessionRegistry(2)
    with registry.claim("trace") as handle:
        registry.cancel_all()
        assert handle.cancel_event.is_set()
    registry.shutdown()
    assert registry.active == 0  # free slots, yet closed: the reason says so
    with pytest.raises(ServerBusy, match="shutting down"), registry.claim("trace"):
        pass


def test_capacity_must_be_positive() -> None:
    with pytest.raises(ValueError, match="capacity"):
        SessionRegistry(0)


def _settings(tmp_path: Path) -> Settings:
    return Settings(workspace_root=tmp_path)


async def test_stream_trace_yields_every_event(tmp_path: Path) -> None:
    probe = EngineProbe()
    registry = SessionRegistry(1)
    request = TraceStartRequest(code="int main(){}")
    try:
        with registry.claim("trace") as handle:
            events: list[TraceEvent] = []
            stream = stream_trace(
                request, _settings(tmp_path), handle, registry, fake_engine_factory(probe)
            )
            async with contextlib.aclosing(stream):
                events = [event async for event in stream]
    finally:
        registry.shutdown()
    assert [e.event for e in events] == ["snapshot"] * 3 + ["completed"]
    assert probe.closed.is_set()


async def test_closing_the_stream_early_cancels_and_closes_the_engine(tmp_path: Path) -> None:
    probe = EngineProbe()
    registry = SessionRegistry(1)
    request = TraceStartRequest(code="int main(){}")
    factory = fake_engine_factory(probe, steps=1, block=True)
    try:
        with registry.claim("trace") as handle:
            stream = stream_trace(request, _settings(tmp_path), handle, registry, factory)
            first = await anext(stream)
            assert first.event == "snapshot"
            pending = asyncio.ensure_future(anext(stream))  # engine now blocks in next()
            await asyncio.sleep(0.05)
            pending.cancel()
            with contextlib.suppress(asyncio.CancelledError, StopAsyncIteration):
                await pending
            await stream.aclose()
            assert handle.cancel_event.is_set()
    finally:
        registry.shutdown()
    assert probe.cancelled.is_set()
    assert probe.closed.is_set()


async def test_a_teardown_after_the_pool_shutdown_runs_off_the_loop(tmp_path: Path) -> None:
    """Closing the engine waits for GDB and removes the workspace: never on the loop."""
    probe = EngineProbe()
    registry = SessionRegistry(1)
    request = TraceStartRequest(code="int main(){}")
    with registry.claim("trace") as handle:
        stream = stream_trace(
            request, _settings(tmp_path), handle, registry, fake_engine_factory(probe)
        )
        assert (await anext(stream)).event == "snapshot"
        await asyncio.to_thread(registry.executor.shutdown, True)
        await stream.aclose()
    assert probe.closed.is_set()
    assert probe.closed_on not in {None, threading.current_thread()}


async def test_a_trace_refused_at_its_first_step_reports_a_busy_server(tmp_path: Path) -> None:
    registry = SessionRegistry(1)
    request = TraceStartRequest(code="int main(){}")
    with registry.claim("trace") as handle:
        stream = stream_trace(
            request, _settings(tmp_path), handle, registry, fake_engine_factory(EngineProbe())
        )
        await asyncio.to_thread(registry.shutdown)
        with pytest.raises(ServerBusy, match="shutting down"):
            await anext(stream)


async def test_a_shutdown_between_two_steps_ends_the_stream_quietly(tmp_path: Path) -> None:
    probe = EngineProbe()
    registry = SessionRegistry(1)
    request = TraceStartRequest(code="int main(){}")
    with registry.claim("trace") as handle:
        stream = stream_trace(
            request, _settings(tmp_path), handle, registry, fake_engine_factory(probe)
        )
        assert (await anext(stream)).event == "snapshot"
        await asyncio.to_thread(registry.shutdown)
        assert [event async for event in stream] == []
    assert probe.closed.is_set()


async def test_a_queued_step_dropped_by_the_shutdown_ends_the_stream(tmp_path: Path) -> None:
    probe = EngineProbe()
    registry = SessionRegistry(1)
    request = TraceStartRequest(code="int main(){}")
    release = threading.Event()
    with registry.claim("trace") as handle:
        stream = stream_trace(
            request, _settings(tmp_path), handle, registry, fake_engine_factory(probe)
        )
        assert (await anext(stream)).event == "snapshot"
        registry.executor.submit(release.wait, 10)  # keeps the only worker busy
        pending = asyncio.ensure_future(anext(stream, None))
        await asyncio.sleep(0.05)
        closing = asyncio.create_task(asyncio.to_thread(registry.shutdown))
        try:
            assert await asyncio.wait_for(pending, 5) is None
        finally:
            release.set()
            await closing
    assert probe.closed.is_set()


async def test_a_queued_teardown_dropped_by_the_shutdown_still_closes_the_engine(
    tmp_path: Path,
) -> None:
    probe = EngineProbe()
    registry = SessionRegistry(1)
    request = TraceStartRequest(code="int main(){}")
    release = threading.Event()
    with registry.claim("trace") as handle:
        stream = stream_trace(
            request, _settings(tmp_path), handle, registry, fake_engine_factory(probe)
        )
        assert (await anext(stream)).event == "snapshot"
        registry.executor.submit(release.wait, 10)  # keeps the only worker busy
        teardown = asyncio.ensure_future(stream.aclose())
        await asyncio.sleep(0.05)
        closing = asyncio.create_task(asyncio.to_thread(registry.shutdown))
        try:
            await asyncio.wait_for(teardown, 5)
            assert probe.closed.is_set()
            assert probe.closed_on not in {None, threading.current_thread()}
        finally:
            release.set()
            await closing


async def test_a_first_event_produced_during_the_shutdown_is_a_busy_server(
    tmp_path: Path,
) -> None:
    registry = SessionRegistry(1)
    request = TraceStartRequest(code="int main(){}")

    class LateEngine:
        def run(self, *_: object) -> Generator[TraceEvent]:
            registry.cancel_all()
            registry._closed = True
            yield CompletedEvent(total_steps=0, exit_code=0)

    with registry.claim("trace") as handle:
        stream = stream_trace(
            request, _settings(tmp_path), handle, registry, lambda *_: LateEngine()
        )
        with pytest.raises(ServerBusy, match="shutting down"):
            await anext(stream)
    registry.shutdown()


async def test_a_trace_whose_worker_cannot_start_is_an_error_and_closes_the_engine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = SessionRegistry(1)
    request = TraceStartRequest(code="int main(){}")
    cannot_start_threads(monkeypatch)
    with registry.claim("trace") as handle:
        stream = stream_trace(
            request, _settings(tmp_path), handle, registry, fake_engine_factory(EngineProbe())
        )
        with pytest.raises(RuntimeError, match="can't start new thread"):
            await anext(stream)
        assert handle.cancel_event.is_set()


async def test_a_cancellation_during_a_dropped_teardown_is_not_swallowed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    probe = EngineProbe()
    registry = SessionRegistry(1)
    request = TraceStartRequest(code="int main(){}")
    release = threading.Event()
    jobs: list[asyncio.Future[object]] = []
    submit = registry.submit

    def recording(call: Callable[[], object]) -> asyncio.Future[object]:
        jobs.append(submit(call))
        return jobs[-1]

    async def session() -> None:
        with registry.claim("trace") as handle:
            stream = stream_trace(
                request, _settings(tmp_path), handle, registry, fake_engine_factory(probe)
            )
            await anext(stream)
            registry.executor.submit(release.wait, 10)  # keeps the only worker busy
            await stream.aclose()

    monkeypatch.setattr(registry, "submit", recording)
    task = asyncio.create_task(session())
    while len(jobs) < 2:  # the first step, then the queued teardown
        await asyncio.sleep(0.01)
    jobs[-1].cancel()  # as the shutdown drops it...
    task.cancel()  # ...in the loop turn the task is cancelled
    try:
        with pytest.raises(asyncio.CancelledError):
            await task
        assert probe.closed.is_set()
    finally:
        release.set()
        registry.shutdown()


async def test_a_teardown_no_thread_can_take_still_closes_the_engine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The last resort: with no thread left to start, the loop closes the engine itself."""
    probe = EngineProbe()
    registry = SessionRegistry(1)
    request = TraceStartRequest(code="int main(){}")
    try:
        with registry.claim("trace") as handle:
            stream = stream_trace(
                request, _settings(tmp_path), handle, registry, fake_engine_factory(probe)
            )
            assert (await anext(stream)).event == "snapshot"
            await asyncio.to_thread(registry.executor.shutdown, True)
            cannot_start_threads(monkeypatch)
            await stream.aclose()
    finally:
        monkeypatch.undo()
        registry.shutdown()
    assert probe.closed_on is threading.current_thread()


class _FailingTeardown:
    """One snapshot, then a teardown that waits for ``release`` and raises."""

    def __init__(self, release: threading.Event) -> None:
        self.release = release
        self.closing = threading.Event()

    def run(self, *_: object) -> Generator[TraceEvent]:
        try:
            yield CompletedEvent(total_steps=0, exit_code=0)
            yield CompletedEvent(total_steps=0, exit_code=0)
        finally:
            self.closing.set()
            self.release.wait(5)
            raise RuntimeError("teardown failed")


@pytest.mark.parametrize("pool", ["live", "shut down"])
async def test_a_teardown_failing_after_its_caller_was_cancelled_is_logged(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, pool: str
) -> None:
    """The close outlives a cancelled caller: its late failure is logged, never left as
    'Future exception was never retrieved'."""
    loop = asyncio.get_running_loop()
    unhandled: list[dict[str, object]] = []
    loop.set_exception_handler(lambda _loop, context: unhandled.append(context))
    release = threading.Event()
    engine = _FailingTeardown(release)
    registry = SessionRegistry(1)
    request = TraceStartRequest(code="int main(){}")
    try:
        with registry.claim("trace") as handle:
            stream = stream_trace(request, _settings(tmp_path), handle, registry, lambda *_: engine)
            await anext(stream)
            if pool == "shut down":
                await asyncio.to_thread(registry.executor.shutdown, True)
            teardown = asyncio.create_task(stream.aclose())
            assert await asyncio.to_thread(engine.closing.wait, 5)
            teardown.cancel()
            with pytest.raises(asyncio.CancelledError):
                await teardown
            del teardown, stream
            release.set()
            await asyncio.to_thread(registry.shutdown)  # the close has run by then
            for _ in range(10):  # its result reaches the loop a few turns later
                await asyncio.sleep(0.01)
            gc.collect()
            await asyncio.sleep(0)
    finally:
        release.set()
        registry.shutdown()
        loop.set_exception_handler(None)
    assert unhandled == []
    failures = [r.exc_info for r in caplog.records if r.name == runner_module.__name__]
    assert [str(info[1]) for info in failures if info] == ["teardown failed"]
