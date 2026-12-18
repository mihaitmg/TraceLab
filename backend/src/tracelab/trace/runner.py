"""Bridge the synchronous trace generator onto the asyncio event loop.

Each event is pulled with one ``next()`` call on a registry worker thread, so
the debugger never runs ahead of a slow client (natural backpressure) and the
event loop never blocks on GDB. Teardown always happens on a worker thread too:
the session's cancel event is set first, which makes an in-flight ``next()``
return promptly, then the generator is closed under a lock so ``close()`` can
never race a running ``next()``. Once the registry's pool is shut down the close
runs on a thread of its own, and inline only when no thread can start.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import logging
import threading
from collections.abc import AsyncGenerator, Callable, Generator
from typing import Protocol

from tracelab.config import Settings
from tracelab.contracts.protocol import RecordingWindow, TraceMode, TraceStartRequest
from tracelab.contracts.snapshot import TraceEvent
from tracelab.trace.engine import TraceEngine
from tracelab.trace.registry import (
    SHUTTING_DOWN,
    ServerBusy,
    SessionHandle,
    SessionRegistry,
    dropped_by_shutdown,
)

logger = logging.getLogger(__name__)


class TraceSource(Protocol):
    def run(
        self,
        code: str,
        stdin: str | None = None,
        mode: TraceMode = "into",
        window: RecordingWindow | None = None,
    ) -> Generator[TraceEvent]: ...


EngineFactory = Callable[[Settings, threading.Event], TraceSource]


def default_engine_factory(settings: Settings, cancel_event: threading.Event) -> TraceSource:
    return TraceEngine(settings, cancel_event=cancel_event)


class _GeneratorPump:
    """Serialises ``next()`` and ``close()`` on a generator driven from pool threads."""

    def __init__(self, events: Generator[TraceEvent]) -> None:
        self._events = events
        self._lock = threading.Lock()

    def next(self) -> TraceEvent | None:
        with self._lock:
            return next(self._events, None)

    def close(self) -> None:
        with self._lock:
            self._events.close()


async def stream_trace(
    request: TraceStartRequest,
    settings: Settings,
    handle: SessionHandle,
    registry: SessionRegistry,
    engine_factory: EngineFactory = default_engine_factory,
) -> AsyncGenerator[TraceEvent]:
    """Yield the trace's wire events; use with :func:`contextlib.aclosing`.

    A shutdown that lands before the first event raises :class:`ServerBusy`; a later one
    ends the stream, as any cancelled trace ends.
    """
    engine = engine_factory(settings, handle.cancel_event)
    pump = _GeneratorPump(
        engine.run(request.code, request.stdin, request.trace_mode, request.window)
    )
    started = False
    try:
        while True:
            event = await _next_event(registry, pump)
            if not started and registry.closed:
                raise ServerBusy(SHUTTING_DOWN)
            if event is None:
                break
            started = True
            yield event
    except ServerBusy:
        if not started:
            raise
    finally:
        handle.cancel_event.set()
        await _close(registry, pump)


async def _next_event(registry: SessionRegistry, pump: _GeneratorPump) -> TraceEvent | None:
    step = registry.submit(pump.next)
    try:
        return await step
    except asyncio.CancelledError:
        if dropped_by_shutdown(step):
            raise ServerBusy(SHUTTING_DOWN) from None
        raise


async def _close(registry: SessionRegistry, pump: _GeneratorPump) -> None:
    """Close the generator on a worker, or on another thread when none can take it."""
    try:
        closing = registry.submit(pump.close)
    except (ServerBusy, RuntimeError):  # shut down, or no thread could be started
        await _close_elsewhere(pump)
        return
    try:
        await asyncio.shield(closing)
    except asyncio.CancelledError:
        if not closing.cancelled():
            closing.add_done_callback(_log_late_failure)  # it runs on, unawaited
            raise
        dropped = dropped_by_shutdown(closing)
        await _close_elsewhere(pump)  # the shutdown dropped it from the queue
        if not dropped:  # the task was cancelled as well
            raise


async def _close_elsewhere(pump: _GeneratorPump) -> None:
    """Close the generator on a thread of its own: the teardown waits for GDB and removes
    the workspace. Inline only when no thread can start."""
    closed: concurrent.futures.Future[None] = concurrent.futures.Future()

    def close() -> None:
        try:
            pump.close()
        except BaseException as exc:
            closed.set_exception(exc)
        else:
            closed.set_result(None)

    try:
        threading.Thread(target=close, name="trace-teardown").start()
    except RuntimeError:  # no thread could be started
        pump.close()
        return
    wrapped = asyncio.wrap_future(closed)
    try:
        await asyncio.shield(wrapped)
    except asyncio.CancelledError:
        wrapped.add_done_callback(_log_late_failure)  # it runs on, unawaited
        raise


def _log_late_failure(closing: asyncio.Future[None]) -> None:
    """Retrieve the outcome of a close its cancelled caller no longer awaits."""
    if not closing.cancelled() and (failure := closing.exception()) is not None:
        logger.error("trace teardown failed after cancellation", exc_info=failure)
