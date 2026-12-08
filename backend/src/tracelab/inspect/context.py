"""Shared state of the inspection passes.

:class:`Inspectors` bundles the session-scoped services (type resolver, heap
ledger, syntactic analyzers, persistent logical-graph containers). :class:`StepFrame`
carries what is specific to one stop of the program.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Protocol

from tracelab.analysis.buffer_bounds import BufferBoundsInferer
from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.context import StopContext
from tracelab.analysis.index_cursors import IndexCursorAnalyzer
from tracelab.analysis.matrix_access import MatrixAccessResolver
from tracelab.analysis.scope_filter import ScopeFilter
from tracelab.config import Settings
from tracelab.contracts.protocol import TraceMode
from tracelab.dwarf.type_resolver import TypeResolver
from tracelab.heap.address_space import is_valid_heap_or_data_address
from tracelab.heap.lifecycle import HeapLedger


class Evaluator(Protocol):
    def evaluate(self, expr: str) -> str | None: ...

    def evaluate_many(self, exprs: Iterable[str]) -> dict[str, str | None]: ...

    def evaluate_int(self, expr: str) -> int | None: ...

    def read_memory_many(
        self, ranges: Sequence[tuple[int, int]]
    ) -> dict[tuple[int, int], bytes | None]: ...


@dataclass(slots=True)
class LogicalContainer:
    """A table of vertex/bucket head pointers discovered in the heap or on the stack."""

    num_vertices: int
    head_addrs: list[str | None]
    elem_type: str


class ContainerRegistry:
    """Adjacency containers persist across steps; the most recently discovered one wins."""

    def __init__(self) -> None:
        self._containers: dict[str, LogicalContainer] = {}

    def register(
        self, owner: str, num_vertices: int, head_addrs: list[str | None], elem_type: str
    ) -> None:
        self._containers[owner] = LogicalContainer(num_vertices, head_addrs, elem_type)

    def latest(self) -> LogicalContainer | None:
        if not self._containers:
            return None
        return next(reversed(self._containers.values()))


@dataclass(slots=True)
class Inspectors:
    settings: Settings
    source: CSourceIndex
    scopes: ScopeFilter
    evaluator: Evaluator
    types: TypeResolver
    heap: HeapLedger
    cursors: IndexCursorAnalyzer
    bounds: BufferBoundsInferer
    matrices: MatrixAccessResolver
    trace_mode: TraceMode = "into"
    containers: ContainerRegistry = field(default_factory=ContainerRegistry)
    stack_addresses: dict[tuple[int, str, str], str] = field(default_factory=dict)
    """``(absolute depth, function, array) -> &array[0]`` captured while the frame was the leaf."""

    def is_live_struct_address(self, address: str | None) -> bool:
        return is_valid_heap_or_data_address(address) and not self.heap.is_released(address)


@dataclass(frozen=True, slots=True)
class StepFrame:
    ctx: StopContext
    step: int
    prev_line_text: str = ""
    """Source text of the line that executed just before this stop."""
