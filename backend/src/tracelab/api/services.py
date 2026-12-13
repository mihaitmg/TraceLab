"""Per-application services shared by the routes (stored on ``app.state``)."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Annotated, Protocol

from fastapi import Depends, Request
from starlette.types import ASGIApp

from tracelab.config import Settings
from tracelab.contracts.audit import AuditResponse
from tracelab.contracts.profile import ProfileResponse
from tracelab.trace.registry import SessionRegistry
from tracelab.trace.runner import EngineFactory


class Auditor(Protocol):
    def __call__(
        self, code: str, stdin: str | None, settings: Settings, /, *, cancel_event: threading.Event
    ) -> AuditResponse: ...


class Profiler(Protocol):
    def __call__(
        self,
        code: str,
        stdin: str | None,
        simulate_cache: bool,
        settings: Settings,
        bind_now: bool,
        /,
        *,
        cancel_event: threading.Event,
    ) -> ProfileResponse: ...


@dataclass(frozen=True, slots=True)
class Services:
    settings: Settings
    registry: SessionRegistry
    engine_factory: EngineFactory
    auditor: Auditor
    profiler: Profiler


def services_of(app: ASGIApp) -> Services:
    services: Services = app.state.services  # type: ignore[attr-defined]
    return services


def _services(request: Request) -> Services:
    return services_of(request.app)


ServicesDep = Annotated[Services, Depends(_services)]
