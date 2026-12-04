"""On-demand Valgrind Memcheck audit endpoint."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, status

from tracelab.api.services import ServicesDep
from tracelab.contracts.audit import AuditResponse
from tracelab.contracts.protocol import AuditRequest
from tracelab.trace.registry import ServerBusy

router = APIRouter()


@router.post("/api/audit")
@router.post("/api/analyze/memory", include_in_schema=False)
async def audit(body: AuditRequest, services: ServicesDep) -> AuditResponse:
    loop = asyncio.get_running_loop()
    try:
        with services.registry.claim("audit"):
            return await loop.run_in_executor(
                services.registry.executor,
                services.auditor,
                body.code,
                body.stdin,
                services.settings,
            )
    except ServerBusy as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc), headers={"Retry-After": "2"}
        ) from exc
