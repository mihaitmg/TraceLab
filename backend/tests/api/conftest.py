"""Fakes and fixtures for API tests that do not need gcc, gdb or valgrind."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tracelab.api.app import create_app
from tracelab.api.services import services_of
from tracelab.config import Settings
from tracelab.contracts.audit import AuditResponse
from tracelab.contracts.profile import ProfileResponse
from tracelab.contracts.protocol import RecordingWindow, TraceMode
from tracelab.contracts.snapshot import CompletedEvent, ExecutionSnapshot, TraceEvent
from tracelab.trace.registry import SessionHandle, SessionKind, SessionRegistry
from tracelab.trace.runner import TraceSource


@dataclass
class EngineProbe:
    """What the fake engines observed, shared across every session of one app."""

    calls: list[tuple[str, str | None, TraceMode]] = field(default_factory=list)
    started: threading.Event = field(default_factory=threading.Event)
    cancelled: threading.Event = field(default_factory=threading.Event)
    closed: threading.Event = field(default_factory=threading.Event)
    closed_on: threading.Thread | None = None
    """The thread that ran the engine's teardown."""
    cancel_events: list[threading.Event] = field(default_factory=list)
    """The cancel event handed to each session's engine, in creation order."""
    windows: list[RecordingWindow | None] = field(default_factory=list)
    """The recording window of each run, in call order."""


class FakeEngine:
    """Yields ``steps`` snapshots; with ``block`` it then waits for cancellation."""

    def __init__(
        self, cancel_event: threading.Event, probe: EngineProbe, steps: int, block: bool
    ) -> None:
        self.cancel_event = cancel_event
        self.probe = probe
        self.steps = steps
        self.block = block
        probe.cancel_events.append(cancel_event)

    def run(
        self,
        code: str,
        stdin: str | None = None,
        mode: TraceMode = "into",
        window: RecordingWindow | None = None,
    ) -> Generator[TraceEvent]:
        self.probe.calls.append((code, stdin, mode))
        self.probe.windows.append(window)
        self.probe.started.set()
        try:
            for step in range(1, self.steps + 1):
                yield ExecutionSnapshot(
                    step=step, line=step + 1, source_file="target.c", call_stack=["main"]
                )
            if self.block:
                if self.cancel_event.wait(10):
                    self.probe.cancelled.set()
                return
            yield CompletedEvent(total_steps=self.steps, exit_code=0)
        finally:
            self.probe.closed_on = threading.current_thread()
            self.probe.closed.set()


def fake_engine_factory(
    probe: EngineProbe, *, steps: int = 3, block: bool = False
) -> Callable[[Settings, threading.Event], TraceSource]:
    def factory(_settings: Settings, cancel_event: threading.Event) -> TraceSource:
        return FakeEngine(cancel_event, probe, steps, block)

    return factory


def fake_auditor(
    code: str, stdin: str | None, _settings: Settings, *, cancel_event: threading.Event
) -> AuditResponse:
    return AuditResponse(status="completed", is_clean=True, stdout=f"{len(code)}:{stdin}")


def fake_profiler(
    code: str,
    stdin: str | None,
    simulate_cache: bool,
    _settings: Settings,
    bind_now: bool,
    *,
    cancel_event: threading.Event,
) -> ProfileResponse:
    return ProfileResponse(
        status="completed",
        stdout=f"{len(code)}:{stdin}:{simulate_cache}:{bind_now}",
        bind_now=bind_now,
    )


def wait_until(predicate: Callable[[], bool], timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def shut_down_after_claim(registry: SessionRegistry, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make a server shutdown land right after the next session claimed its slot."""
    claim = registry.claim

    @contextmanager
    def closing(kind: SessionKind) -> Iterator[SessionHandle]:
        with claim(kind) as handle:
            registry.shutdown()
            yield handle

    monkeypatch.setattr(registry, "claim", closing)


def cannot_start_threads(monkeypatch: pytest.MonkeyPatch) -> None:
    """What ``Thread.start()`` does once the process or the container is out of tasks."""

    def refuse(_thread: threading.Thread) -> None:
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(threading.Thread, "start", refuse)


def registry_of(app: FastAPI) -> SessionRegistry:
    return services_of(app).registry


@pytest.fixture
def api_settings(tmp_path: Path) -> Settings:
    return Settings(workspace_root=tmp_path / "workspace", ws_start_timeout_sec=5.0)


@pytest.fixture
def probe() -> EngineProbe:
    return EngineProbe()


@pytest.fixture
def make_client(api_settings: Settings, probe: EngineProbe) -> Iterator[Callable[..., TestClient]]:
    clients: list[TestClient] = []

    def make(
        *,
        steps: int = 3,
        block: bool = False,
        settings: Settings | None = None,
        **overrides: object,
    ) -> TestClient:
        base = settings or api_settings
        if overrides:
            base = base.model_copy(update=overrides)
        app = create_app(
            base,
            engine_factory=fake_engine_factory(probe, steps=steps, block=block),
            auditor=fake_auditor,
            profiler=fake_profiler,
        )
        client = TestClient(app)
        client.__enter__()
        clients.append(client)
        return client

    yield make
    for client in clients:
        client.__exit__(None, None, None)
