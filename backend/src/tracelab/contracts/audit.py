"""Canonical Valgrind Memcheck audit response contract."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from tracelab.contracts.snapshot import WireModel

AuditStatus = Literal["completed", "compile_error", "timeout", "error"]


class ValgrindFrame(WireModel):
    ip: str = ""
    fn: str = "??"
    file: str = ""
    line: int = 0
    is_user_code: bool = False


class ValgrindAux(WireModel):
    """An auxiliary note of an error record and the stack that follows it, if any."""

    text: str
    stack: list[ValgrindFrame] = Field(default_factory=list)


class ValgrindDiagnostic(WireModel):
    """One Memcheck error record. Leak records have ``kind`` starting with ``Leak_``."""

    id: str
    kind: str
    what: str
    aux: list[ValgrindAux] = Field(default_factory=list)
    bytes_leaked: int = 0
    blocks_leaked: int = 0
    file: str = ""
    line: int = 0
    function: str = ""
    occurrences: int = 1
    """How many times this error context fired (from ``<errorcounts>``)."""
    stack: list[ValgrindFrame] = Field(default_factory=list)

    @property
    def is_leak(self) -> bool:
        return self.kind.startswith("Leak_")


class HeapSummary(WireModel):
    in_use_at_exit_bytes: int = 0
    in_use_at_exit_blocks: int = 0
    total_allocs: int = 0
    total_frees: int = 0
    total_bytes_allocated: int = 0


class LeakSummary(WireModel):
    definitely_lost_bytes: int = 0
    definitely_lost_blocks: int = 0
    indirectly_lost_bytes: int = 0
    indirectly_lost_blocks: int = 0
    possibly_lost_bytes: int = 0
    possibly_lost_blocks: int = 0
    still_reachable_bytes: int = 0
    still_reachable_blocks: int = 0
    suppressed_bytes: int = 0
    suppressed_blocks: int = 0

    @property
    def total_leaked_bytes(self) -> int:
        return (
            self.definitely_lost_bytes
            + self.indirectly_lost_bytes
            + self.possibly_lost_bytes
            + self.still_reachable_bytes
        )


class HeapSiteCost(WireModel):
    """Heap cost charged to one user-source line that calls into the allocator or other code."""

    file: str
    line: int
    function: str
    callees: list[str] = Field(default_factory=list)
    cur_bytes: int = 0
    cur_blocks: int = 0
    total_bytes: int = 0
    total_blocks: int = 0
    freed_bytes: int = 0
    freed_blocks: int = 0


class AuditResponse(WireModel):
    status: AuditStatus
    is_clean: bool = False
    compile_error: str | None = None
    detail: str | None = None
    """Why the audit did not complete normally (timeout, out of memory, cancellation,
    internal failure), or, on a ``completed`` audit, why its report is not whole (the
    Memcheck XML never closed or the heap totals are missing): such an audit is never
    clean."""
    exit_code: int | None = None
    signal: str | None = None
    """Set when the program was killed by a signal (``SIGSEGV``) instead of exiting."""
    stdout: str = ""
    stderr: str = ""
    log: str = ""
    """Human-readable Memcheck report (Valgrind text layout, without ``==PID==`` prefixes)."""
    heap_summary: HeapSummary = Field(default_factory=HeapSummary)
    leak_summary: LeakSummary = Field(default_factory=LeakSummary)
    errors: list[ValgrindDiagnostic] = Field(default_factory=list)
    heap_sites: list[HeapSiteCost] = Field(default_factory=list)
