"""Client -> server request models for the trace WebSocket, audit and profile endpoints."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from tracelab.contracts.snapshot import WireModel

MAX_SOURCE_BYTES = 64 * 1024
MAX_STDIN_BYTES = 64 * 1024

TraceMode = Literal["into", "over"]


class WindowBound(WireModel):
    """The ``hit``-th GDB breakpoint hit on source ``line`` since the program started
    (a loop header is hit once, on entering the loop)."""

    line: int = Field(ge=1)
    hit: int = Field(default=1, ge=1, le=1_000_000)


class RecordingWindow(WireModel):
    """Record snapshots only between two bounds; the rest of the run is fast-forwarded."""

    start: WindowBound | None = None
    """``None`` records from the start of ``main``."""
    stop: WindowBound | None = None
    """``None`` records until the program ends."""

    @model_validator(mode="after")
    def _has_a_bound(self) -> RecordingWindow:
        if self.start is None and self.stop is None:
            raise ValueError("a recording window needs a start or a stop")
        return self


class TraceStartRequest(WireModel):
    action: Literal["start"] = "start"
    code: str = Field(max_length=MAX_SOURCE_BYTES)
    stdin: str | None = Field(default=None, max_length=MAX_STDIN_BYTES)
    trace_mode: TraceMode = "into"
    """``into`` steps into user-defined functions; ``over`` treats calls as one step."""
    window: RecordingWindow | None = None


class AuditRequest(WireModel):
    code: str = Field(max_length=MAX_SOURCE_BYTES)
    stdin: str | None = Field(default=None, max_length=MAX_STDIN_BYTES)


class ProfileRequest(WireModel):
    code: str = Field(max_length=MAX_SOURCE_BYTES)
    stdin: str | None = Field(default=None, max_length=MAX_STDIN_BYTES)
    simulate_cache: bool = Field(default=False, strict=True)
    """Also simulate a fixed-geometry cache (slower; adds the miss counters)."""
    bind_now: bool = Field(default=True, strict=True)
    """Run with ``LD_BIND_NOW=1``: the dynamic loader resolves every library symbol before
    ``main``, so lazy-binding work (``_dl_fixup``, ``_dl_runtime_resolve``) stays out of the
    profile. ``False`` leaves lazy binding on, to study PLT/GOT resolution."""


class HealthResponse(WireModel):
    status: Literal["ok"] = "ok"
    service: Literal["tracelab"] = "tracelab"
    version: str
    schema_version: int
    active_sessions: int
    capacity: int
