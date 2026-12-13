"""Run a blocking on-demand job (audit, profile) in a session slot off the event loop."""

from __future__ import annotations

import asyncio
import functools
import logging
from collections.abc import Callable
from typing import Any

from fastapi import HTTPException, status

from tracelab.api.services import Services
from tracelab.trace.registry import ServerBusy, SessionKind

logger = logging.getLogger(__name__)


async def run_in_slot[T](
    services: Services, kind: SessionKind, job: Callable[..., T], *args: Any
) -> T:
    """Hold one registry slot of ``kind`` while ``job(*args, cancel_event=...)`` runs on
    the session pool.

    ``cancel_event`` is the slot's: the registry sets it on shutdown, and so does a
    cancelled request, which then keeps the slot until the worker has stopped (a second
    cancellation stops waiting). ``CancelledError`` always propagates.
    Raises ``HTTPException(503)`` with ``Retry-After`` when every slot is taken.
    """
    loop = asyncio.get_running_loop()
    try:
        with services.registry.claim(kind) as handle:
            call = functools.partial(job, *args, cancel_event=handle.cancel_event)
            worker = loop.run_in_executor(services.registry.executor, call)
            try:
                return await asyncio.shield(worker)
            except asyncio.CancelledError:
                handle.cancel_event.set()
                await asyncio.wait({worker})
                if not worker.cancelled() and (failure := worker.exception()) is not None:
                    logger.error("%s job failed after cancellation", kind, exc_info=failure)
                raise
    except ServerBusy as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc), headers={"Retry-After": "2"}
        ) from exc
