"""Canonical v6 execution-snapshot wire contract.

Field names of the core snapshot are preserved from the legacy engine so the
semantics stay identical; duplicate aliases were removed. These models are the
single source of truth: the frontend TypeScript types are generated from them.

Bump :data:`SCHEMA_VERSION` whenever a field is added, removed or changes meaning:
the frontend refuses snapshots of any other version, so a backend left running
older code is reported instead of being rendered with missing fields.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION: Literal[6] = 6

Scalar = int | float | str
FreedVia = Literal["free", "tcache", "realloc"]
"""How a heap block was released: an observed ``free()`` call, glibc tcache metadata
found in its bytes (released by a path source-level tracking missed), or a ``realloc``
that moved it."""
LeakCheck = Literal["complete", "truncated", "inconclusive", "untracked"]
"""How trustworthy the leak verdict of one step is: ``complete`` (every tracked block was
judged), ``truncated`` (the graph hit its node cap), ``inconclusive`` (a gate or read budget
stopped the pass) or ``untracked`` (code the trace cannot observe ran, so no verdict)."""
LeakKind = Literal["definite", "indirect"]
"""``definite``: no other lost block points at it; ``indirect``: reachable only from lost blocks."""
ExitBlockState = Literal["still_reachable", "possibly_lost", "lost"]
"""Valgrind-style category of a block alive at exit: reached from a start pointer, only
from an interior pointer, or unreachable."""


class WireModel(BaseModel):
    # Defaulted fields are always serialized, so the exported (serialization-mode)
    # schema marks them required and generated TypeScript types are non-optional.
    # JSON has no infinity or NaN: they go out as text, since ``null`` is no ``Scalar``.
    model_config = ConfigDict(
        extra="forbid",
        json_schema_serialization_defaults_required=True,
        ser_json_inf_nan="strings",
    )


# --------------------------------------------------------------------- arrays
class CompoundElement(WireModel):
    """One struct element of an array of value structs (scalar fields only)."""

    fields: dict[str, Scalar]
    label: str
    value: Scalar
    secondary: str
    address: str | None = None


ArrayElement = Scalar | CompoundElement


class MatrixAccess(WireModel):
    """Syntactically resolved ``m[row][col]`` access on the current line/function."""

    row_var: str | None = None
    row_val: int | None = None
    col_var: str | None = None
    col_val: int | None = None
    target_repr: str | None = None


class ArraySnapshot(WireModel):
    name: str
    type: str
    kind: Literal["array", "matrix"] = "array"
    element_type: str = ""
    is_compound: bool = False
    capacity: int | None = None
    elements: list[ArrayElement] = Field(default_factory=list)
    """1D payload. Empty for matrices, which use ``rows``."""
    dimensions: list[int] | None = None
    rows: list[list[Scalar]] | None = None
    access: MatrixAccess | None = None
    active_indices: dict[str, int] = Field(default_factory=dict)
    """Syntactically proven subscript cursors -> current value."""
    frame_depth: int = 0
    """Index into ``call_stack`` (outermost = 0) of the frame whose variable holds or
    reaches this array. Cursors and matrix access are resolved in that frame."""


# --------------------------------------------------------------------- heap accounting
class AllocationSite(WireModel):
    """Where a tracked heap block was allocated."""

    line: int
    function: str
    size: int
    """Requested size in bytes."""
    step: int
    """Step of the stop that observed the allocation; ``0`` when it happened before the
    first recorded stop (before a recording window opened)."""


class LeakSite(WireModel):
    """Where and when a tracked heap block was lost."""

    line: int
    """The line that dropped the last reference."""
    function: str
    step: int
    """Step of the stop that proved the block unreachable; ``0`` (with ``line`` 0) when it
    was lost before a recording window opened."""
    kind: LeakKind
    holder: str | None = None
    """The expression that referenced the block at its last proof (``chain->next``)."""


class HeapStats(WireModel):
    """Running heap counters of tracked blocks, sent on every snapshot."""

    live_bytes: int = 0
    live_blocks: int = 0
    total_allocated_bytes: int = 0
    total_allocs: int = 0
    total_freed_bytes: int = 0
    total_frees: int = 0
    leaked_bytes: int = 0
    leaked_blocks: int = 0
    peak_bytes: int = 0
    """Highest ``live_bytes`` seen at any stop so far."""
    untracked_blocks: int = 0
    """Blocks drawn without a proven size; they are missing from every byte counter."""
    leak_check: LeakCheck = "complete"
    lost_before_window_bytes: int = 0
    """Bytes of blocks that leaked before a recording window opened; they count once, here."""
    lost_before_window_blocks: int = 0


class ExitBlock(WireModel):
    """A tracked block still allocated when ``main`` returned."""

    address: str
    size: int
    allocation: AllocationSite
    state: ExitBlockState


class HeapExitReport(WireModel):
    """Categorised blocks alive at the normal exit of ``main``."""

    still_reachable_bytes: int = 0
    still_reachable_blocks: int = 0
    possibly_lost_bytes: int = 0
    possibly_lost_blocks: int = 0
    lost_bytes: int = 0
    lost_blocks: int = 0
    blocks: list[ExitBlock] = Field(default_factory=list)


# --------------------------------------------------------------------- graph
class GraphNode(WireModel):
    id: str
    type: str
    c_type: str = ""
    label: str
    status: Literal["active", "freed", "leaked"] = "active"
    fields: dict[str, Any]
    is_active: bool
    is_freed: bool = False
    is_dangling: bool = False
    pointers: list[str] = Field(default_factory=list)
    """Stack variables (or ``table[i]`` slots) currently pointing at this node."""
    self_ref_order: list[str] = Field(default_factory=list)
    """Self-referential pointer fields in declaration order (tree slot ordering)."""
    freed_via: FreedVia | None = None
    """How a freed block was released (see :data:`FreedVia`)."""
    freed_by: str | None = None
    """Pointer expression of the observed ``free()`` call (``freed_via == "free"``)."""
    allocation: AllocationSite | None = None
    """Where the block was allocated, when its size was tracked."""
    leak: LeakSite | None = None
    """Set when ``status == "leaked"``."""


class GraphEdge(WireModel):
    source: str
    target: str
    label: str
    """The real C struct field name (``next``, ``adj[2]``) — never fabricated."""
    field_order_idx: int = 0
    directed: bool = True
    is_active_edge: bool = False
    active_metric_label: str | None = None


class LogicalGraphPayload(WireModel):
    nodes: list[GraphNode] = Field(default_factory=list)
    edges: list[GraphEdge] = Field(default_factory=list)
    is_forest: bool = False


class GraphSnapshot(WireModel):
    nodes: list[GraphNode] = Field(default_factory=list)
    edges: list[GraphEdge] = Field(default_factory=list)
    logical_graph: LogicalGraphPayload | None = None


# --------------------------------------------------------------------- memory safety
class LocalHazard(WireModel):
    """Why a local's value is unsafe to use.

    ``dangling``: a pointer holding the address of a released heap block.
    ``uaf_read`` / ``oob_read``: a value loaded through a pointer to a released block,
    or from outside an array's bounds; it stays tagged until the variable is assigned
    again or its frame returns.
    """

    kind: Literal["dangling", "uaf_read", "oob_read"]
    address: str | None = None
    """The released block the pointer holds (``dangling``) or was read from (``uaf_read``)."""
    freed_via: FreedVia | None = None
    line: int | None = None
    """Line of the read that produced the value (``uaf_read`` / ``oob_read``)."""
    expression: str | None = None
    """The access that produced the value (``gone->id``, ``scores[k]``)."""


class MemoryWarning(WireModel):
    """A memory-safety violation committed by the line executed just before this stop."""

    kind: Literal["use_after_free", "out_of_bounds", "leak"]
    access: Literal["read", "write"] | None = None
    """``None`` only for ``leak``."""
    line: int
    """The line that performed the access (``leak``: the line that dropped the last reference)."""
    function: str
    expression: str
    """The access as written in the source: ``gone->id``, ``*p``, ``scores[k]``.
    For ``leak``: the holder expression, or ``"block 0x…"`` when unknown."""
    pointer: str
    """The pointer or array expression dereferenced or indexed: ``gone``, ``scores``.
    For ``leak``: the holder's root variable, or ``""``."""
    address: str | None = None
    """The released block (``use_after_free``) or the lost block (``leak``)."""
    freed_via: FreedVia | None = None
    index: int | None = None
    """The subscript value (``out_of_bounds``)."""
    length: int | None = None
    """The proven element count the subscript exceeded (``out_of_bounds``)."""
    target: str | None = None
    """The local that received the value of a read (``stale`` in ``int stale = gone->id;``)."""
    allocation: AllocationSite | None = None
    """Where the lost block was allocated (``leak``)."""
    leak_kind: LeakKind | None = None
    last_reachable_step: int | None = None
    """Last step at which the block was proven reachable (``leak``); a gap to the leak step
    means the loss happened inside a window of unjudged steps."""


# --------------------------------------------------------------------- frames
class CallerFrame(WireModel):
    """A suspended caller on the user call stack and its scope-filtered locals."""

    depth: int
    """Index into ``call_stack`` (outermost = 0)."""
    function: str
    line: int | None = None
    """The line the caller is suspended on (its call site)."""
    locals: dict[str, Scalar] = Field(default_factory=dict)
    hazards: dict[str, LocalHazard] = Field(default_factory=dict)
    """Unsafe locals of this frame, keyed like :attr:`locals`."""


class StackFrames(WireModel):
    locals: dict[str, Scalar] = Field(default_factory=dict)
    """Locals of the leaf frame (``call_stack[-1]``)."""
    hazards: dict[str, LocalHazard] = Field(default_factory=dict)
    """Unsafe locals of the leaf frame, keyed like :attr:`locals`."""
    callers: list[CallerFrame] = Field(default_factory=list)
    """Every caller frame, outermost first."""


class ValueOrigin(WireModel):
    """A scalar local whose value was syntactically loaded from ``array[index]``."""

    array: str
    index: int


# --------------------------------------------------------------------- windows
class WindowOpening(WireModel):
    """Where a recording window opened: the ``hit``-th arrival at ``start_line``."""

    start_line: int
    hit: int


class WindowOutcome(WireModel):
    """How a windowed run used its recording window, sent once on completion."""

    start_reached: bool
    """``False`` when the program ended before the start bound or, in a window without one,
    before ``main``: no snapshot was recorded."""
    stop_reached: bool
    stop_line: int | None
    """The line of the stop bound when it was reached."""
    tail_fast_forwarded: bool
    """``True`` when the run continued past the stop bound without recording."""


# --------------------------------------------------------------------- events
class ExecutionSnapshot(WireModel):
    event: Literal["snapshot"] = "snapshot"
    schema_version: Literal[6] = SCHEMA_VERSION
    step: int
    line: int
    source_file: str
    call_stack: list[str]
    arrays: list[ArraySnapshot] = Field(default_factory=list)
    graph: GraphSnapshot = Field(default_factory=GraphSnapshot)
    logical_graph: LogicalGraphPayload | None = None
    stack_frames: StackFrames = Field(default_factory=StackFrames)
    value_origins: dict[str, ValueOrigin] = Field(default_factory=dict)
    memory_warnings: list[MemoryWarning] = Field(default_factory=list)
    """Use-after-free, out-of-bounds and leak findings of the line run since the previous stop."""
    heap: HeapStats | None = None
    """Heap accounting at this stop; ``None`` only in recordings made before schema v5."""
    stdout_delta: str | None = None
    window: WindowOpening | None = None
    """Set on the first snapshot of a trace whose recording window has a start."""
    status: Literal["running"] = "running"


class CompletedEvent(WireModel):
    event: Literal["completed"] = "completed"
    total_steps: int
    exit_code: int | None = None
    signal: str | None = None
    """Set when the program was killed by a signal (``SIGSEGV``) instead of exiting."""
    stdout_delta: str | None = None
    """Program output produced after the last snapshot (final ``printf``s, exit flush)."""
    heap_exit: HeapExitReport | None = None
    """Blocks alive when ``main`` returned; ``None`` on ``exit()``, a crash, a timeout or an
    inexact ledger."""
    window: WindowOutcome | None = None
    """Set only when the run was started with a recording window."""


class ErrorEvent(WireModel):
    event: Literal["error"] = "error"
    error_type: str
    """``TimeoutError``, ``StepLimitExceeded``, ``DebuggerError``, ``InvalidRequest``,
    ``InvalidWindow`` (a window bound past the source, or with no code at or after it),
    ``ServerBusy`` and the other runner failures."""
    detail: str


class CompileErrorEvent(WireModel):
    event: Literal["compile_error"] = "compile_error"
    stderr: str


TraceEvent = ExecutionSnapshot | CompletedEvent | ErrorEvent | CompileErrorEvent
