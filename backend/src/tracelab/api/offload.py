"""Run a blocking on-demand job (audit, profile) in a session slot off the event loop."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from fastapi import HTTPException, status

from tracelab.api.services import Services
from tracelab.trace.registry import ServerBusy, SessionKind


async def run_in_slot[T](
    services: Services, kind: SessionKind, job: Callable[..., T], *args: Any
) -> T:
    """Hold one registry slot of ``kind`` while ``job(*args)`` runs on the session pool.

    Raises ``HTTPException(503)`` with ``Retry-After`` when every slot is taken.
    """
    loop = asyncio.get_running_loop()
    try:
        with services.registry.claim(kind):
            return await loop.run_in_executor(services.registry.executor, job, *args)
    except ServerBusy as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc), headers={"Retry-After": "2"}
        ) from exc
