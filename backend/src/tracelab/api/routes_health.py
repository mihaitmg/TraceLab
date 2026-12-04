"""Liveness / capacity probe (used by the container HEALTHCHECK and the smoke test)."""

from __future__ import annotations

from fastapi import APIRouter

from tracelab import __version__
from tracelab.api.services import ServicesDep
from tracelab.contracts.protocol import HealthResponse
from tracelab.contracts.snapshot import SCHEMA_VERSION

router = APIRouter()


@router.get("/api/health")
async def health(services: ServicesDep) -> HealthResponse:
    return HealthResponse(
        version=__version__,
        schema_version=SCHEMA_VERSION,
        active_sessions=services.registry.active,
        capacity=services.registry.capacity,
    )
