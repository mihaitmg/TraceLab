"""On-demand Valgrind Callgrind profile endpoint."""

from __future__ import annotations

from fastapi import APIRouter

from tracelab.api.offload import run_in_slot
from tracelab.api.services import ServicesDep
from tracelab.contracts.profile import ProfileResponse
from tracelab.contracts.protocol import ProfileRequest

router = APIRouter()


@router.post("/api/profile")
async def profile(body: ProfileRequest, services: ServicesDep) -> ProfileResponse:
    return await run_in_slot(
        services,
        "profile",
        services.profiler,
        body.code,
        body.stdin,
        body.simulate_cache,
        services.settings,
        body.bind_now,
    )
