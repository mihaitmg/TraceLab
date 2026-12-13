"""``/ws/trace``: stream one trace session over a WebSocket.

Protocol: the client sends one :class:`TraceStartRequest`; the server streams
``snapshot`` events and ends with exactly one terminal ``completed`` / ``error`` /
``compile_error`` event, then closes the socket. A client that disconnects
mid-trace cancels its session (and only its session).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status
from pydantic import ValidationError

from tracelab.analysis.c_source import source_lines
from tracelab.api.guards import origin_allowed
from tracelab.api.services import Services, services_of
from tracelab.contracts.protocol import TraceStartRequest
from tracelab.contracts.snapshot import ErrorEvent
from tracelab.trace.registry import ServerBusy, SessionHandle
from tracelab.trace.runner import stream_trace

logger = logging.getLogger(__name__)
router = APIRouter()

EMPTY_SOURCE_DETAIL = "No C source code was provided for tracing."
WS_TRY_AGAIN_LATER = 1013


async def _close(websocket: WebSocket, code: int = status.WS_1000_NORMAL_CLOSURE) -> None:
    with contextlib.suppress(Exception):  # the client may already be gone
        await websocket.close(code)


async def _reject(websocket: WebSocket, event: ErrorEvent, code: int) -> None:
    with contextlib.suppress(Exception):
        await websocket.send_text(event.model_dump_json())
    await _close(websocket, code)


async def _receive_payload(websocket: WebSocket) -> bytes:
    message = await websocket.receive()
    if message["type"] == "websocket.disconnect":
        raise WebSocketDisconnect(message.get("code", status.WS_1000_NORMAL_CLOSURE))
    text = message.get("text")
    return message.get("bytes") or b"" if text is None else text.encode()


async def _read_start(websocket: WebSocket, services: Services) -> TraceStartRequest | None:
    timeout = services.settings.ws_start_timeout_sec
    try:
        payload = await asyncio.wait_for(_receive_payload(websocket), timeout)
    except TimeoutError:
        detail = f"No start request received within {timeout:g}s."
        await _reject(websocket, ErrorEvent(error_type="StartTimeout", detail=detail), 1008)
        return None
    # uvicorn's --ws-max-size bounds what is buffered; this holds whatever it is set to.
    limit = services.settings.max_request_bytes
    if len(payload) > limit:
        detail = f"The start request exceeds {limit} bytes."
        event = ErrorEvent(error_type="InvalidRequest", detail=detail)
        await _reject(websocket, event, status.WS_1009_MESSAGE_TOO_BIG)
        return None
    try:
        request = TraceStartRequest.model_validate_json(payload.decode("utf-8", errors="replace"))
    except ValidationError as exc:
        detail = "; ".join(
            f"{'.'.join(str(p) for p in err['loc']) or 'body'}: {err['msg']}"
            for err in exc.errors(include_url=False)
        )
        await _reject(websocket, ErrorEvent(error_type="InvalidRequest", detail=detail), 1008)
        return None
    if not request.code.strip():
        event = ErrorEvent(error_type="EmptySourceError", detail=EMPTY_SOURCE_DETAIL)
        await _reject(websocket, event, 1008)
        return None
    if (problem := window_error(request)) is not None:
        await _reject(websocket, ErrorEvent(error_type="InvalidWindow", detail=problem), 1008)
        return None
    return request


def window_error(request: TraceStartRequest) -> str | None:
    """Why the request's recording window cannot apply to its source (checked before a
    session slot is claimed); a line without code is found by the debugger later."""
    window = request.window
    if window is None:
        return None
    lines = len(source_lines(request.code))  # as the tracer's source index counts them
    for bound, name in ((window.start, "starts"), (window.stop, "stops")):
        if bound is not None and bound.line > lines:
            return (
                f"the recording window {name} on line {bound.line}, "
                f"past the end of the program ({lines} lines)"
            )
    return None


async def _watch_client(websocket: WebSocket, handle: SessionHandle) -> None:
    """Cancel the session as soon as the client goes away; ignore anything else it sends."""
    with contextlib.suppress(Exception):
        while (await websocket.receive())["type"] != "websocket.disconnect":
            pass
    handle.cancel_event.set()


async def _stream(
    websocket: WebSocket, request: TraceStartRequest, handle: SessionHandle, services: Services
) -> None:
    watcher = asyncio.create_task(_watch_client(websocket, handle))
    events = stream_trace(
        request,
        services.settings,
        handle,
        services.registry.executor,
        services.engine_factory,
    )
    try:
        async with contextlib.aclosing(events):
            async for event in events:
                if handle.cancel_event.is_set():
                    break
                try:
                    await websocket.send_text(event.model_dump_json())
                except Exception:  # client vanished between events
                    handle.cancel_event.set()
                    break
    finally:
        watcher.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await watcher
    await _close(websocket)


@router.websocket("/ws/trace")
async def trace_socket(websocket: WebSocket) -> None:
    services = services_of(websocket.app)
    origin = websocket.headers.get("origin")
    if not origin_allowed(origin, websocket.headers.get("host"), services.settings.allowed_origins):
        logger.warning("rejected trace socket from origin %s", origin)
        await websocket.close(status.WS_1008_POLICY_VIOLATION)
        return

    await websocket.accept()
    try:
        request = await _read_start(websocket, services)
    except WebSocketDisconnect:
        return
    if request is None:
        return

    try:
        with services.registry.claim("trace") as handle:
            logger.info("trace %s started (mode=%s)", handle.id, request.trace_mode)
            await _stream(websocket, request, handle, services)
            logger.info("trace %s finished", handle.id)
    except ServerBusy as exc:
        await _reject(
            websocket, ErrorEvent(error_type="ServerBusy", detail=str(exc)), WS_TRY_AGAIN_LATER
        )
