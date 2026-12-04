"""Canonical v4 execution-snapshot wire contract.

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

SCHEMA_VERSION: Literal[4] = 4

Scalar = int | float | str
FreedVia = Literal["free", "tcache"]
"""How a heap block was released: an observed ``free()`` call, or glibc tcache metadata
found in its bytes (released by a path source-level tracking missed)."""


class WireModel(BaseModel):
    # Defaulted fields are always serialized, so the exported (serialization-mode)
    # schema marks them required and generated TypeScript types are non-optional.
    model_config = ConfigDict(extra="forbid", json_schema_serialization_defaults_required=True)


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


# --------------------------------------------------------------------- graph
class GraphNode(WireModel):
    id: str
    type: str
    c_type: str = ""
    label: str
    status: Literal["active", "freed"] = "active"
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

    kind: Literal["use_after_free", "out_of_bounds"]
    access: Literal["read", "write"]
    line: int
    """The line that performed the access."""
    function: str
    expression: str
    """The access as written in the source: ``gone->id``, ``*p``, ``scores[k]``."""
    pointer: str
    """The pointer or array expression dereferenced or indexed: ``gone``, ``scores``."""
    address: str | None = None
    """The released block (``use_after_free``)."""
    freed_via: FreedVia | None = None
    index: int | None = None
    """The subscript value (``out_of_bounds``)."""
    length: int | None = None
    """The proven element count the subscript exceeded (``out_of_bounds``)."""
    target: str | None = None
    """The local that received the value of a read (``stale`` in ``int stale = gone->id;``)."""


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


# --------------------------------------------------------------------- events
class ExecutionSnapshot(WireModel):
    event: Literal["snapshot"] = "snapshot"
    schema_version: Literal[4] = SCHEMA_VERSION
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
    """Use-after-free and out-of-bounds accesses of the line executed since the previous stop."""
    stdout_delta: str | None = None
    status: Literal["running"] = "running"


class CompletedEvent(WireModel):
    event: Literal["completed"] = "completed"
    total_steps: int
    exit_code: int | None = None
    signal: str | None = None
    """Set when the program was killed by a signal (``SIGSEGV``) instead of exiting."""
    stdout_delta: str | None = None
    """Program output produced after the last snapshot (final ``printf``s, exit flush)."""


class ErrorEvent(WireModel):
    event: Literal["error"] = "error"
    error_type: str
    detail: str


class CompileErrorEvent(WireModel):
    event: Literal["compile_error"] = "compile_error"
    stderr: str


TraceEvent = ExecutionSnapshot | CompletedEvent | ErrorEvent | CompileErrorEvent
