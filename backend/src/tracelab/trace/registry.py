"""Bounded registry of live trace, audit and profile sessions.

Every session owns its own cancel event and its own processes; nothing here
ever reaches into another session (the legacy server killed *every* tracer when
a new one started). The registry only bounds how many run at once, hands out a
worker pool sized to that bound, and cancels everything on shutdown.
"""

from __future__ import annotations

import asyncio
import threading
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import CancelledError, ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Literal

SessionKind = Literal["trace", "audit", "profile"]


class ServerBusy(Exception):
    """Every session slot is taken, or the server is shutting down."""


SHUTTING_DOWN = "the server is shutting down"


@dataclass(slots=True)
class SessionHandle:
    kind: SessionKind
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    cancel_event: threading.Event = field(default_factory=threading.Event)


class SessionRegistry:
    def __init__(self, capacity: int) -> None:
        if capacity < 1:
            raise ValueError("capacity must be at least 1")
        self.capacity = capacity
        self._lock = threading.Lock()
        self._sessions: dict[str, SessionHandle] = {}
        self._closed = False
        # A session runs at most one blocking call at a time, so one worker per slot.
        self.executor = ThreadPoolExecutor(max_workers=capacity, thread_name_prefix="session")

    @property
    def active(self) -> int:
        with self._lock:
            return len(self._sessions)

    @property
    def closed(self) -> bool:
        """:meth:`shutdown` has begun."""
        with self._lock:
            return self._closed

    def sessions(self) -> list[SessionHandle]:
        with self._lock:
            return list(self._sessions.values())

    @contextmanager
    def claim(self, kind: SessionKind) -> Iterator[SessionHandle]:
        """Reserve a slot for the duration of the block, or raise :class:`ServerBusy`."""
        handle = SessionHandle(kind)
        with self._lock:
            if self._closed:
                raise ServerBusy(SHUTTING_DOWN)
            if len(self._sessions) >= self.capacity:
                raise ServerBusy(f"all {self.capacity} session slots are in use")
            self._sessions[handle.id] = handle
        try:
            yield handle
        finally:
            with self._lock:
                self._sessions.pop(handle.id, None)

    def submit[T](self, call: Callable[[], T]) -> asyncio.Future[T]:
        """Run ``call`` on a session worker, or raise :class:`ServerBusy` once the pool is
        closed: a shutdown can land after :meth:`claim` let the session in.

        A worker thread that cannot start stays a ``RuntimeError``. The pool has queued
        the call by then, so it is disarmed: its caller gives the slot back.
        """
        refused = threading.Event()

        def run() -> T:
            if refused.is_set():
                raise CancelledError
            return call()

        try:
            job = self.executor.submit(run)
        except RuntimeError as exc:
            refused.set()
            if self.closed:
                raise ServerBusy(SHUTTING_DOWN) from exc
            raise
        return asyncio.wrap_future(job)

    def cancel_all(self) -> None:
        for handle in self.sessions():
            handle.cancel_event.set()

    def shutdown(self) -> None:
        """Refuse new sessions, cancel live ones and wait for their workers to unwind."""
        with self._lock:
            self._closed = True
        self.cancel_all()
        self.executor.shutdown(wait=True, cancel_futures=True)


def dropped_by_shutdown(job: asyncio.Future[Any]) -> bool:
    """``job`` was cancelled while still queued by :meth:`SessionRegistry.shutdown`, not
    through a cancellation of the current task."""
    task = asyncio.current_task()
    return job.cancelled() and (task is None or not task.cancelling())
