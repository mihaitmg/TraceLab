"""Client -> server request models for the trace WebSocket and audit endpoint."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from tracelab.contracts.snapshot import WireModel

MAX_SOURCE_BYTES = 64 * 1024
MAX_STDIN_BYTES = 64 * 1024

TraceMode = Literal["into", "over"]


class TraceStartRequest(WireModel):
    action: Literal["start"] = "start"
    code: str = Field(max_length=MAX_SOURCE_BYTES)
    stdin: str | None = Field(default=None, max_length=MAX_STDIN_BYTES)
    trace_mode: TraceMode = "into"
    """``into`` steps into user-defined functions; ``over`` treats calls as one step."""


class AuditRequest(WireModel):
    code: str = Field(max_length=MAX_SOURCE_BYTES)
    stdin: str | None = Field(default=None, max_length=MAX_STDIN_BYTES)


class HealthResponse(WireModel):
    status: Literal["ok"] = "ok"
    service: Literal["tracelab"] = "tracelab"
    version: str
    schema_version: int
    active_sessions: int
    capacity: int
