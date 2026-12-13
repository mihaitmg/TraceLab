"""Per-application services shared by the routes (stored on ``app.state``)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request
from starlette.types import ASGIApp

from tracelab.config import Settings
from tracelab.contracts.audit import AuditResponse
from tracelab.contracts.profile import ProfileResponse
from tracelab.trace.registry import SessionRegistry
from tracelab.trace.runner import EngineFactory

Auditor = Callable[[str, str | None, Settings], AuditResponse]
Profiler = Callable[[str, str | None, bool, Settings, bool], ProfileResponse]
"""``(code, stdin, simulate_cache, settings, bind_now)``."""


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
