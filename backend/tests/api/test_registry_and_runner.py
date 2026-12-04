"""Session registry bounds and the sync-generator-to-async bridge."""

from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path

import pytest

from tracelab.config import Settings
from tracelab.contracts.protocol import TraceStartRequest
from tracelab.contracts.snapshot import TraceEvent
from tracelab.trace.registry import ServerBusy, SessionRegistry
from tracelab.trace.runner import stream_trace

from .conftest import EngineProbe, fake_engine_factory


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
    with pytest.raises(ServerBusy), registry.claim("trace"):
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
                request, _settings(tmp_path), handle, registry.executor, fake_engine_factory(probe)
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
            stream = stream_trace(request, _settings(tmp_path), handle, registry.executor, factory)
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


async def test_stream_tears_down_inline_after_pool_shutdown(tmp_path: Path) -> None:
    probe = EngineProbe()
    registry = SessionRegistry(1)
    request = TraceStartRequest(code="int main(){}")
    with registry.claim("trace") as handle:
        stream = stream_trace(
            request, _settings(tmp_path), handle, registry.executor, fake_engine_factory(probe)
        )
        assert (await anext(stream)).event == "snapshot"
        await asyncio.to_thread(registry.executor.shutdown, True)
        await stream.aclose()
    assert probe.closed.is_set()
