"""Pass 4: project the mathematical graph ``G = (V, E)`` out of the memory mesh.

Three shapes are recognised, all from structure rather than names:

1. **Direct vertex table** — a ``S **`` table (or embedded ``S *t[N]``) whose
   slots point at structs that point at each other (a DSU of ``UFNode *``):
   vertex ``i`` is slot ``i`` and edges are the physical pointers between slots.
2. **Adjacency lists** — table slot ``u`` heads a chain of edge nodes; each
   chain node's first scalar field is the destination vertex and its second
   scalar (if any) labels the edge (``weight: 4``).
3. **Index forest** — a 1D ``int`` buffer proven self-indexed by syntax
   (``p[p[x]]``, ``p[i] = i``, ``x != p[x]``): slot ``i`` points to ``p[i]``.

Self-loops are dropped; edge labels are real field names or ``field: value``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from tracelab.analysis.c_lexicon import leaf_name
from tracelab.analysis.index_forest import is_self_indexed_buffer
from tracelab.contracts.snapshot import (
    ArraySnapshot,
    GraphEdge,
    GraphNode,
    GraphSnapshot,
    LogicalGraphPayload,
    Scalar,
)
from tracelab.heap.address_space import extract_hex_address, is_null_or_invalid_address
from tracelab.inspect.classifier import ClassifiedFrame
from tracelab.inspect.context import Inspectors, LogicalContainer, StepFrame
from tracelab.inspect.graph_semantics import DiscoveredEdge, VariableRoles, vertex_domain_arrays

MAX_CHAIN_LENGTH = 32
INDEXED_TAG_SUFFIX = "]"


def vertex_id(index: int) -> str:
    return f"vertex-{index}"


def is_scalar_field(value: Any) -> bool:
    text = str(value)
    return text != "NULL" and not text.lower().startswith("0x") and not text.startswith("ptr[")


def points_to_itself(node: GraphNode | None) -> bool:
    """A block holding its own address in a pointer field (a self-rooted vertex).

    The physical mesh omits self-loops, so this is read from the field values. An
    adjacency-list chain node never points at itself; a table whose heads do is a
    direct vertex table. Without this check a table still being filled (only
    self-rooted vertices plus one fresh, uninitialised block) was read as adjacency
    chains and the fresh block's zeroed first scalar became a spurious edge to
    vertex 0.
    """
    if node is None:
        return False
    own = extract_hex_address(node.id)
    if own is None:
        return False
    return any(
        not is_scalar_field(value) and extract_hex_address(str(value)) == own
        for value in node.fields.values()
    )


def _is_table_slot_tag(tag: str) -> bool:
    """``nodes[3]`` style pointer badges come from the table itself, not from a local."""
    clean = tag.rsplit(":", maxsplit=1)[-1]
    return clean.endswith(INDEXED_TAG_SUFFIX) and "[" in clean and "->" not in clean


@dataclass(frozen=True, slots=True)
class _TableView:
    heads: list[str | None]
    head_index: Mapping[str, int]
    nodes_by_id: Mapping[str, GraphNode]
    outgoing: Mapping[str, list[GraphEdge]]
    metric: ArraySnapshot | None
    """First non-compound 1D array with one slot per vertex (``dist[]``, ``parent[]``)."""
    num_vertices: int


@dataclass(frozen=True, slots=True)
class LogicalProjection:
    payload: LogicalGraphPayload
    physical_fallback: GraphSnapshot | None = None
    """For index forests: IndexNode cards to show when the physical mesh is empty."""


class LogicalGraphBuilder:
    def __init__(self, ins: Inspectors) -> None:
        self.ins = ins
        self.roles = VariableRoles()

    def build(
        self,
        physical: GraphSnapshot,
        arrays: Sequence[ArraySnapshot],
        frame: ClassifiedFrame,
        step: StepFrame,
    ) -> LogicalProjection | None:
        container = self.ins.containers.latest()
        if (
            container is not None
            and 1 <= container.num_vertices <= self.ins.settings.max_graph_nodes
        ):
            return LogicalProjection(self._from_container(container, physical, arrays, frame))
        return self._index_forest(arrays, frame, step)

    # ------------------------------------------------------------------ containers
    def _from_container(
        self,
        container: LogicalContainer,
        physical: GraphSnapshot,
        arrays: Sequence[ArraySnapshot],
        frame: ClassifiedFrame,
    ) -> LogicalGraphPayload:
        num_v = container.num_vertices
        heads = container.head_addrs[:num_v]
        head_index = {
            addr: idx
            for idx, addr in enumerate(heads)
            if addr is not None and not is_null_or_invalid_address(addr)
        }
        nodes_by_id = {n.id: n for n in physical.nodes}
        outgoing: dict[str, list[GraphEdge]] = {}
        for edge in physical.edges:
            outgoing.setdefault(edge.source, []).append(edge)
        direct = any(
            e.source in head_index and e.target in head_index for e in physical.edges
        ) or any(points_to_itself(nodes_by_id.get(addr)) for addr in head_index)
        metric = next(iter(vertex_domain_arrays(arrays, num_v)), None)

        view = _TableView(heads, head_index, nodes_by_id, outgoing, metric, num_v)
        if direct:
            return self._direct_table(view)
        return self._adjacency_lists(view, arrays, frame.locals)

    def _direct_table(self, view: _TableView) -> LogicalGraphPayload:
        heads, head_index, nodes_by_id = view.heads, view.head_index, view.nodes_by_id
        outgoing, metric, num_v = view.outgoing, view.metric, view.num_vertices
        pointers: dict[int, list[str]] = {}
        if metric is not None:
            for name, idx in metric.active_indices.items():
                if 0 <= idx < num_v:
                    pointers.setdefault(idx, []).append(name)

        edges: list[GraphEdge] = []
        out_degree: dict[int, int] = {}
        for u, addr in enumerate(heads):
            if addr is None or self.ins.heap.is_released(addr):
                continue
            node = nodes_by_id.get(addr)
            if node is not None:
                for tag in node.pointers:
                    clean = tag.rsplit(":", maxsplit=1)[-1]
                    if not _is_table_slot_tag(clean) and clean not in pointers.get(u, []):
                        pointers.setdefault(u, []).append(clean)
            for edge in outgoing.get(addr, []):
                v = head_index.get(edge.target)
                if v is None or v == u:
                    continue
                out_degree[u] = out_degree.get(u, 0) + 1
                edges.append(
                    GraphEdge(
                        source=vertex_id(u),
                        target=vertex_id(v),
                        label=edge.label,
                        field_order_idx=edge.field_order_idx,
                    )
                )

        nodes: list[GraphNode] = []
        for i in range(num_v):
            fields: dict[str, Any] = {"vertex": i}
            summary: str | None = None
            if metric is not None and i < len(metric.elements):
                value = metric.elements[i]
                fields[metric.name] = value
                summary = f"{metric.name}: {value}"
            else:
                addr = heads[i] if i < len(heads) else None
                node = nodes_by_id.get(addr) if addr else None
                if node is not None:
                    for key, value in node.fields.items():
                        if not is_scalar_field(value) or isinstance(value, list):
                            continue
                        fields[key] = value
                        if summary is None and value != i:
                            summary = f"{key}: {value}"
            nodes.append(self._vertex(i, fields, summary, pointers.get(i, [])))
        is_forest = max(out_degree.values(), default=0) <= 1
        return LogicalGraphPayload(nodes=nodes, edges=edges, is_forest=is_forest)

    def _adjacency_lists(
        self, view: _TableView, arrays: Sequence[ArraySnapshot], locals_: Mapping[str, Scalar]
    ) -> LogicalGraphPayload:
        heads, head_index, nodes_by_id = view.heads, view.head_index, view.nodes_by_id
        outgoing, metric, num_v = view.outgoing, view.metric, view.num_vertices
        heap = self.ins.heap
        discovered: list[DiscoveredEdge] = []
        for u, start in enumerate(heads):
            current = start
            visited: set[str] = set()
            while (
                current
                and not is_null_or_invalid_address(current)
                and current not in visited
                and len(visited) < MAX_CHAIN_LENGTH
            ):
                visited.add(current)
                node = nodes_by_id.get(current)
                live_out = outgoing.get(current, [])
                if node is not None and not node.is_freed and not heap.is_released(current):
                    to_head = next((e for e in live_out if e.target in head_index), None)
                    if to_head is not None and current not in head_index:
                        v = head_index[to_head.target]
                        if v != u:
                            discovered.append(DiscoveredEdge(u, v, to_head.label))
                        break
                    edge = self._chain_edge(node, u, num_v)
                    if edge is not None:
                        discovered.append(edge)
                next_addr: str | None = live_out[0].target if live_out else None
                if next_addr is None:
                    block = heap.get(current)
                    if block is not None and block.edges:
                        next_addr = block.edges[0].target
                current = next_addr

        roles = self.roles.assign(discovered, locals_, arrays, num_v)
        nodes: list[GraphNode] = []
        for i in range(num_v):
            fields: dict[str, Any] = {"vertex": i}
            summary: str | None = None
            if metric is not None and i < len(metric.elements):
                fields[metric.name] = metric.elements[i]
                summary = f"{metric.name}: {metric.elements[i]}"
            nodes.append(self._vertex(i, fields, summary, roles.vertex_pointers.get(i, [])))

        edges: list[GraphEdge] = []
        for found in discovered:
            if found.u == found.v:
                continue
            is_active = roles.active_edge == (found.u, found.v) and found.is_active
            edges.append(
                GraphEdge(
                    source=vertex_id(found.u),
                    target=vertex_id(found.v),
                    label=found.label,
                    is_active_edge=found.is_active,
                    active_metric_label=roles.metric_label if is_active else None,
                )
            )
        return LogicalGraphPayload(nodes=nodes, edges=edges, is_forest=False)

    @staticmethod
    def _chain_edge(node: GraphNode, u: int, num_v: int) -> DiscoveredEdge | None:
        scalars = [(k, v) for k, v in node.fields.items() if is_scalar_field(v)]
        pointer_fields = [k for k, v in node.fields.items() if not is_scalar_field(v)]
        if not scalars:
            return None
        dest = scalars[0][1]
        if not isinstance(dest, int) or isinstance(dest, bool) or not 0 <= dest < num_v:
            return None
        if dest == u:
            return None
        if len(scalars) >= 2:
            label = f"{scalars[1][0]}: {scalars[1][1]}"
        else:
            label = pointer_fields[0] if pointer_fields else ""
        metrics = [
            float(v)
            for _, v in scalars[1:]
            if isinstance(v, int | float) and not isinstance(v, bool)
        ]
        traversal = [
            p.rsplit(":", maxsplit=1)[-1] for p in node.pointers if "->" not in p and "[" not in p
        ]
        return DiscoveredEdge(u, dest, label, metrics, traversal)

    @staticmethod
    def _vertex(
        index: int, fields: dict[str, Any], summary: str | None, ptrs: list[str]
    ) -> GraphNode:
        return GraphNode(
            id=vertex_id(index),
            type="LogicalVertex",
            c_type="Vertex",
            label=f"Node {index} ({summary})" if summary else f"Node {index}",
            fields=fields,
            is_active=bool(ptrs),
            pointers=list(ptrs),
        )

    # ------------------------------------------------------------------ index forest
    def _index_forest(
        self, arrays: Sequence[ArraySnapshot], frame: ClassifiedFrame, step: StepFrame
    ) -> LogicalProjection | None:
        ins = self.ins
        for arr in arrays:
            size = len(arr.elements)
            if (
                arr.is_compound
                or arr.kind == "matrix"
                or not 2 <= size <= ins.settings.max_graph_nodes
            ):
                continue
            if not is_self_indexed_buffer(ins.source.clean_text, arr.name):
                continue
            parents: list[int] = []
            for elem in arr.elements:
                if not isinstance(elem, int) or isinstance(elem, bool) or not 0 <= elem < size:
                    break
                parents.append(elem)
            if len(parents) != size:
                continue

            badges: dict[int, list[str]] = {}
            for name, idx in arr.active_indices.items():
                if 0 <= idx < size:
                    badges.setdefault(idx, []).append(name)
            for name in ins.cursors.proven_indices(step.ctx.func, arr.name, step.ctx.line):
                value = frame.leaf_scalars.get(name)
                if value is not None and 0 <= value < size and name not in badges.get(value, []):
                    badges.setdefault(value, []).append(name)

            field = leaf_name(arr.name)
            index_nodes: list[GraphNode] = []
            logical_nodes: list[GraphNode] = []
            index_edges: list[GraphEdge] = []
            logical_edges: list[GraphEdge] = []
            for i, parent in enumerate(parents):
                ptrs = badges.get(i, [])
                index_nodes.append(
                    GraphNode(
                        id=f"idx-{i}",
                        type="IndexNode",
                        c_type=f"Index [{i}]",
                        label=f"[{i}] → {parent}",
                        fields={
                            "index": i,
                            field: parent,
                            "role": "root" if parent == i else "child",
                        },
                        is_active=bool(ptrs),
                        pointers=list(ptrs),
                    )
                )
                logical_nodes.append(self._vertex(i, {"vertex": i, field: parent}, None, ptrs))
                if parent != i:
                    index_edges.append(
                        GraphEdge(source=f"idx-{i}", target=f"idx-{parent}", label=field)
                    )
                    logical_edges.append(
                        GraphEdge(source=vertex_id(i), target=vertex_id(parent), label=field)
                    )
            return LogicalProjection(
                LogicalGraphPayload(nodes=logical_nodes, edges=logical_edges, is_forest=True),
                GraphSnapshot(nodes=index_nodes, edges=index_edges),
            )
        return None
