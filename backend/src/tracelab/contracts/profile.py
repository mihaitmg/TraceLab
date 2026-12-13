"""Canonical Valgrind Callgrind profile response contract.

Costs are Callgrind's exact event counts: ``Ir`` (instructions executed) always, and
the simulated-cache events (``Dr`` .. ``DLmw``) only when ``cache`` is set. The cache is
a fixed geometry Valgrind simulates, never the host CPU's.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from tracelab.contracts.snapshot import WireModel

ProfileStatus = Literal["completed", "compile_error", "timeout", "error"]


class CacheLevel(WireModel):
    name: Literal["I1", "D1", "LL"]
    size_bytes: int
    line_bytes: int
    associativity: int


class CacheGeometry(WireModel):
    """The cache Callgrind simulated (reported back from its ``desc:`` headers)."""

    simulated: Literal[True] = True
    levels: list[CacheLevel] = Field(default_factory=list)


class ProfileCosts(WireModel):
    """Event counts; cache events stay ``0`` when the cache was not simulated."""

    ir: int = 0
    """Instructions executed."""
    dr: int = 0
    """Data reads."""
    dw: int = 0
    """Data writes."""
    i1mr: int = 0
    """L1 instruction-cache read misses."""
    d1mr: int = 0
    """L1 data-cache read misses."""
    d1mw: int = 0
    """L1 data-cache write misses."""
    ilmr: int = 0
    """Last-level cache instruction read misses."""
    dlmr: int = 0
    """Last-level cache data read misses."""
    dlmw: int = 0
    """Last-level cache data write misses."""


class FunctionCost(WireModel):
    name: str
    file: str = ""
    """The user source name for user functions, ``""`` for library code."""
    is_user: bool = False
    calls: int = 0
    """Times the function was called (every recursion level)."""
    self_cost: ProfileCosts = Field(default_factory=ProfileCosts)
    inclusive_cost: ProfileCosts = Field(default_factory=ProfileCosts)
    """Self cost plus everything it called, never above the program totals."""


class LineCost(WireModel):
    file: str
    line: int
    function: str = ""
    calls: int = 0
    """Calls made from this line."""
    self_cost: ProfileCosts = Field(default_factory=ProfileCosts)
    inclusive_cost: ProfileCosts = Field(default_factory=ProfileCosts)
    """Self cost plus the calls made from this line to other functions (recursive
    calls are not added again), never above its function's inclusive cost."""


class ProfileResponse(WireModel):
    status: ProfileStatus
    compile_error: str | None = None
    detail: str | None = None
    exit_code: int | None = None
    signal: str | None = None
    stdout: str = ""
    stderr: str = ""
    log: str = ""
    complete: bool = False
    """The profile's totals line was read: the dump is whole, not cut off."""
    call_graph_reliable: bool = True
    """Call counts and inclusive costs can be trusted. ``False`` on arm64, where Valgrind
    decodes a plain branch as a call, so only self costs and totals are exact there."""
    bind_now: bool = True
    """The run had ``LD_BIND_NOW=1``: no lazy symbol binding was collected inside ``main``."""
    cache: CacheGeometry | None = None
    """``None`` for an instructions-only run: cache counters were not simulated."""
    totals: ProfileCosts = Field(default_factory=ProfileCosts)
    user_self: ProfileCosts = Field(default_factory=ProfileCosts)
    """Self cost of all the user's code, including instructions without line info
    (line 0), which no ``LineCost`` row shows: the rows can sum to slightly less."""
    functions: list[FunctionCost] = Field(default_factory=list)
    functions_dropped: int = 0
    """Library functions beyond the row cap that were left out."""
    lines: list[LineCost] = Field(default_factory=list)
