"""State of one pointer crawl: the BFS waves, deferred reads and what the crawl found.

Besides the graph, a crawl reports per visited container (heap block, stack or
data struct) the *words* it decoded (:class:`DecodedBlock`): pointer targets and
integer fields, embedded array items, and the slots of tables and integers of
buffers it points to (memory it reaches, so words it holds transitively).
``complete`` says whether they cover every pointer the container may hold; a
nested struct or union value holding a pointer, a capped embedded array or a
table of unknown length do not. It also reports, per address, the shortest path
(``chain->next``) from a frame variable through pointers read this step.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from tracelab.contracts.snapshot import ArraySnapshot, GraphEdge, GraphNode, GraphSnapshot
from tracelab.heap.lifecycle import HeapBlock
from tracelab.inspect.classifier import ClassifiedFrame
from tracelab.inspect.context import StepFrame

if TYPE_CHECKING:
    from tracelab.inspect.struct_reads import StructReads

WorkItem = tuple[str, str, str]
"""``(address, struct type, owner path)``."""


@dataclass(slots=True)
class DecodedBlock:
    words: list[int] = field(default_factory=list)
    complete: bool = True
    pointers: list[int] = field(default_factory=list)
    """Words read from pointers whose declared target may itself hold pointers
    (``void *``, ``S *``, ``T **``): the leak pass asks whether their targets were read."""


@dataclass(slots=True)
class PendingTable:
    owner_addr: str
    owner_path: str
    field: str
    elem_type: str
    length: int
    target_addr: str
    out_edges: list[GraphEdge]


@dataclass(slots=True)
class PendingBuffer:
    owner_addr: str
    owner_path: str
    field: str
    elem_type: str
    length: int
    sisters: dict[str, int]
    expr: str


@dataclass(slots=True)
class CrawlState:
    emitted: set[str] = field(default_factory=set)
    queued: set[str] = field(default_factory=set)
    references: dict[str, int] = field(default_factory=dict)
    pointers: dict[str, list[str]] = field(default_factory=dict)
    nodes: list[GraphNode] = field(default_factory=list)
    edges: list[GraphEdge] = field(default_factory=list)
    seen_edges: set[tuple[str, str, str]] = field(default_factory=set)
    embedded: list[ArraySnapshot] = field(default_factory=list)
    decoded: dict[str, DecodedBlock] = field(default_factory=dict)
    held: dict[str, str] = field(default_factory=dict)
    """Root address -> the frame variable that references it."""
    outgoing: dict[str, list[tuple[str, str]]] = field(default_factory=dict)
    """Live container -> ``(target, field label)`` of every pointer read from it."""

    def ref(self, addr: str) -> None:
        self.references[addr] = self.references.get(addr, 0) + 1

    def point(self, addr: str, label: str) -> None:
        names = self.pointers.setdefault(addr, [])
        if label not in names:
            names.append(label)

    def add_edge(self, edge: GraphEdge) -> None:
        key = (edge.source, edge.target, edge.label)
        if key not in self.seen_edges:
            self.seen_edges.add(key)
            self.edges.append(edge)

    def block(self, addr: str) -> DecodedBlock:
        """The words decoded so far for the container at ``addr``."""
        return self.decoded.setdefault(addr, DecodedBlock())

    def word(self, addr: str, value: int) -> None:
        self.block(addr).words.append(value)

    def aimed(self, addr: str, value: int) -> None:
        """The container at ``addr`` points at ``value`` through a pointer-holding type."""
        self.block(addr).pointers.append(value)

    def incomplete(self, addr: str) -> None:
        self.block(addr).complete = False

    def hold(self, addr: str, variable: str) -> None:
        """``variable`` (a frame root) references ``addr``; the first one named wins."""
        self.held.setdefault(addr, variable)

    def refer(self, source: str, target: str, label: str) -> None:
        """The live container ``source`` holds a pointer to ``target`` in field ``label``."""
        self.outgoing.setdefault(source, []).append((target, label))

    def resolve_holders(self) -> dict[str, str]:
        """Address -> shortest path from a frame variable, breadth first over live pointers.

        Paths start only at variables: retained orphans and freed blocks are crawled
        too, but nothing references them, and freed memory is never read so it has no
        outgoing pointers. The order the crawl visited blocks in cannot change a path.
        """
        paths = dict(self.held)
        queue = deque(paths)
        while queue:
            source = queue.popleft()
            for target, label in self.outgoing.get(source, ()):
                if target not in paths:
                    paths[target] = f"{paths[source]}->{label}"
                    queue.append(target)
        return paths

    def freed_node(self, addr: str, type_name: str, block: HeapBlock | None) -> GraphNode:
        """A ``[FREED]`` card replayed from the ledger (freed memory is never read)."""
        pointing = self.pointers.get(addr, [])
        return GraphNode(
            id=addr,
            type=type_name,
            c_type=type_name,
            label="FREED",
            status="freed",
            fields=dict(block.fields) if block and block.fields else {"status": "FREED"},
            is_active=bool(pointing),
            is_freed=True,
            is_dangling=True,
            pointers=list(pointing),
            self_ref_order=list(block.self_ref_order) if block else [],
            freed_via=block.freed_via if block else None,
            freed_by=block.freed_by_expr if block else None,
        )


@dataclass(slots=True)
class Wave:
    """Everything one BFS level reads and appends to."""

    frame: ClassifiedFrame
    step: StepFrame
    state: CrawlState
    reads: StructReads
    """This crawl's struct values (one cache per stop)."""
    frontier: list[WorkItem] = field(default_factory=list)
    tables: list[PendingTable] = field(default_factory=list)
    buffers: list[PendingBuffer] = field(default_factory=list)

    def enqueue(self, addr: str, struct_type: str, owner: str) -> None:
        if addr not in self.state.queued and addr not in self.state.emitted:
            self.state.queued.add(addr)
            self.frontier.append((addr, struct_type, owner))

    def link(self, edge: GraphEdge, out_edges: list[GraphEdge]) -> None:
        self.state.ref(edge.target)
        out_edges.append(edge)
        self.state.add_edge(edge)


@dataclass(slots=True)
class Node:
    """The struct currently being expanded."""

    addr: str
    struct_type: str
    owner: str
    field_types: dict[str, str]
    sisters: dict[str, int]
    fields: dict[str, Any] = field(default_factory=dict)
    out_edges: list[GraphEdge] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class CrawlResult:
    graph: GraphSnapshot
    embedded_arrays: list[ArraySnapshot]
    references: dict[str, int]
    decoded: dict[str, DecodedBlock] = field(default_factory=dict)
    """Words of every visited container, keyed like :attr:`GraphNode.id`."""
    holders: dict[str, str] = field(default_factory=dict)
    """Address -> shortest path (``chain->next``) from a frame variable that reaches it."""
    truncated: bool = False
    """The crawl stopped at ``max_graph_nodes`` with unvisited work left."""
