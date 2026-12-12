"""On-demand Valgrind Memcheck audit endpoint."""

from __future__ import annotations

from fastapi import APIRouter

from tracelab.api.offload import run_in_slot
from tracelab.api.services import ServicesDep
from tracelab.contracts.audit import AuditResponse
from tracelab.contracts.protocol import AuditRequest

router = APIRouter()


@router.post("/api/audit")
@router.post("/api/analyze/memory", include_in_schema=False)
async def audit(body: AuditRequest, services: ServicesDep) -> AuditResponse:
    return await run_in_slot(
        services, "audit", services.auditor, body.code, body.stdin, services.settings
    )
