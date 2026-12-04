"""Pass 3: breadth-first crawl of the struct pointer graph.

Seeds are the struct roots of the frame (pointer variables, stack structs, table
slots), blocks freed on this very step (so the ``[FREED]`` card shows where the
``free()`` happened) and allocated blocks seen within the orphan-retention
window (function epilogues briefly drop the only reference). Each BFS level is
dereferenced in one batched round trip; pointer tables and primitive buffers
found in a level are read in one more.

Freed blocks are never dereferenced: their last observed fields and outgoing
edges are replayed from the heap ledger. Field names on edges are the real
struct member names (``next``, ``adj[2]``).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from tracelab.analysis.c_lexicon import is_system_or_runtime_symbol
from tracelab.contracts.snapshot import ArraySnapshot, GraphEdge, GraphNode, GraphSnapshot
from tracelab.dwarf.ptype_parser import array_element_type
from tracelab.dwarf.type_resolver import FieldShape, TypeKind
from tracelab.gdb.errors import TraceAbort
from tracelab.gdb.mi_values import (
    format_scalar_val,
    parse_gdb_array,
    parse_gdb_struct_body,
    parse_scalar,
)
from tracelab.heap.address_space import (
    extract_hex_address,
    is_explicit_null,
    is_null_or_invalid_address,
    is_valid_heap_or_data_address,
)
from tracelab.heap.lifecycle import UNKNOWN_BLOCK_TYPE, BlockState, HeapBlock
from tracelab.heap.tcache import looks_tcache_poisoned
from tracelab.inspect.arrays import (
    StructArrayReader,
    parse_address_slots,
    pointer_slice_expr,
    typed_slice_expr,
)
from tracelab.inspect.classifier import ClassifiedFrame, display_name
from tracelab.inspect.context import Inspectors, StepFrame

logger = logging.getLogger(__name__)

NULL_FIELD = "NULL"

WorkItem = tuple[str, str, str]
"""``(address, struct type, owner path)``."""


def display_field_value(raw: str) -> Any:
    """Scalar field for a card: numbers parsed, char arrays trimmed to their literal."""
    text = raw.strip()
    if not text.startswith('"'):
        return format_scalar_val(parse_scalar(text))
    idx = 1
    while idx < len(text):
        if text[idx] == "\\":
            idx += 2
            continue
        if text[idx] == '"':
            return text[: idx + 1]
        idx += 1
    return text


def _pointer_target(raw: str) -> str | None:
    if is_explicit_null(raw, is_known_pointer=True) or is_null_or_invalid_address(raw):
        return None
    return extract_hex_address(raw)


@dataclass(slots=True)
class _PendingTable:
    owner_addr: str
    owner_path: str
    field: str
    elem_type: str
    length: int
    target_addr: str
    out_edges: list[GraphEdge]


@dataclass(slots=True)
class _PendingBuffer:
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


@dataclass(slots=True)
class _Wave:
    """Everything one BFS level reads and appends to."""

    frame: ClassifiedFrame
    step: StepFrame
    state: CrawlState
    frontier: list[WorkItem] = field(default_factory=list)
    tables: list[_PendingTable] = field(default_factory=list)
    buffers: list[_PendingBuffer] = field(default_factory=list)

    def enqueue(self, addr: str, struct_type: str, owner: str) -> None:
        if addr not in self.state.queued and addr not in self.state.emitted:
            self.state.queued.add(addr)
            self.frontier.append((addr, struct_type, owner))

    def link(self, edge: GraphEdge, out_edges: list[GraphEdge]) -> None:
        self.state.ref(edge.target)
        out_edges.append(edge)
        self.state.add_edge(edge)


@dataclass(slots=True)
class _Node:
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


class PointerCrawler:
    def __init__(self, ins: Inspectors) -> None:
        self.ins = ins
        self.struct_arrays = StructArrayReader(ins)

    # ------------------------------------------------------------------ entry
    def crawl(self, frame: ClassifiedFrame, step: StepFrame) -> CrawlResult:
        state = CrawlState()
        frontier = self._seed(frame, step, state)
        cap = self.ins.settings.max_graph_nodes
        while frontier and len(state.nodes) < cap:
            room = cap - len(state.nodes)
            wave = _Wave(frame, step, state)
            self._expand(frontier[:room], wave)
            frontier = frontier[room:] + wave.frontier

        emitted = state.emitted
        edges = [e for e in state.edges if e.source in emitted and e.target in emitted]
        self.ins.heap.purge_unreferenced(step.step, state.references)
        return CrawlResult(
            GraphSnapshot(nodes=state.nodes, edges=edges), state.embedded, state.references
        )

    def _seed(self, frame: ClassifiedFrame, step: StepFrame, state: CrawlState) -> list[WorkItem]:
        frontier: list[WorkItem] = []

        def push(addr: str, struct_type: str, owner: str) -> None:
            if addr not in state.queued:
                state.queued.add(addr)
                frontier.append((addr, struct_type, owner))

        for label, (addr, struct_type) in frame.struct_roots.items():
            if is_system_or_runtime_symbol(struct_type, struct_type):
                continue
            if is_valid_heap_or_data_address(addr):
                shown = display_name(label)
                state.point(addr, shown)
                state.ref(addr)
                push(addr, struct_type, shown)

        heap = self.ins.heap
        for block in heap.freed_on(step.step):
            if is_valid_heap_or_data_address(block.address):
                if block.freed_by_var:
                    state.point(block.address, block.freed_by_var)
                state.ref(block.address)
                push(block.address, block.type, block.freed_by_var or "freed")

        for block in heap.retained_orphans(step.step, self.ins.settings.orphan_retention_steps):
            if not is_valid_heap_or_data_address(block.address):
                continue
            if block.type and not is_system_or_runtime_symbol(block.type, block.type):
                push(block.address, block.type, "heap")
        return frontier

    # ------------------------------------------------------------------ one BFS level
    def _expand(self, batch: list[WorkItem], wave: _Wave) -> None:
        ins = self.ins
        candidates: list[WorkItem] = []
        for addr, struct_type, owner in batch:
            if addr in wave.state.emitted or not is_valid_heap_or_data_address(addr):
                continue
            if ins.heap.is_released(addr):
                self._emit_freed(addr, struct_type, owner, wave)
            else:
                candidates.append((addr, struct_type, owner))
        if not candidates:
            return

        exprs = {addr: ins.types.deref_expr(stype, addr) for addr, stype, _ in candidates}
        values = ins.evaluator.evaluate_many(exprs.values())
        for addr, struct_type, owner in candidates:
            raw = values.get(exprs[addr])
            if not raw:
                continue
            try:
                self._visit(addr, struct_type, owner, raw, wave)
            except TraceAbort:
                raise
            except Exception:  # one unreadable node never aborts the crawl
                logger.debug("cannot expand node %s", addr, exc_info=True)
        if wave.tables or wave.buffers:
            self._read_pending(wave)

    def _emit_freed(self, addr: str, struct_type: str, owner: str, wave: _Wave) -> None:
        heap = self.ins.heap
        block = heap.get(addr)
        wave.state.emitted.add(addr)
        saved_type = block.type if block and block.type != UNKNOWN_BLOCK_TYPE else struct_type
        wave.state.nodes.append(self._freed_node(addr, saved_type, block, wave.state))
        if block is None:
            return
        for edge in block.edges:
            target_block = heap.get(edge.target)
            if target_block is None or target_block.state is BlockState.PURGED:
                continue
            freed_before = (target_block.freed_at_step or 0) <= (block.freed_at_step or 0)
            if target_block.state is BlockState.FREED and freed_before:
                wave.state.ref(edge.target)
                target_type = target_block.type or saved_type
                wave.enqueue(edge.target, target_type, f"{owner}->{edge.label}")
            wave.state.add_edge(edge)

    @staticmethod
    def _freed_node(
        addr: str, type_name: str, block: HeapBlock | None, state: CrawlState
    ) -> GraphNode:
        pointing = state.pointers.get(addr, [])
        freed_by = block.freed_by_expr if block else None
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
            freed_via=("free" if freed_by else "tcache") if block else None,
            freed_by=freed_by,
        )

    # ------------------------------------------------------------------ one node
    def _visit(self, addr: str, struct_type: str, owner: str, raw: str, wave: _Wave) -> None:
        ins = self.ins
        raw_fields = parse_gdb_struct_body(raw)
        if not raw_fields:
            return
        wave.state.emitted.add(addr)
        field_types = ins.types.struct_fields(struct_type)
        block = ins.heap.ensure(addr, struct_type, wave.step.step)

        poisoned = looks_tcache_poisoned(addr, raw_fields, field_types, ins.heap.is_known)
        if poisoned and block.observed_clean:
            ins.heap.mark_freed(addr, wave.step.step)
            wave.state.nodes.append(self._freed_node(addr, struct_type, block, wave.state))
            return

        node = _Node(
            addr, struct_type, owner, field_types, self._sister_scalars(raw_fields, field_types)
        )
        summary: list[str] = []
        self_refs: list[str] = []
        order = list(field_types)
        for name, value in raw_fields.items():
            decl = field_types.get(name, "").strip()
            if value.startswith("{") and value.endswith("}"):
                self._aggregate_field(node, name, decl, value, wave)
                continue
            shape = ins.types.field_shape(decl, value)
            if not shape.is_pointer:
                shown = display_field_value(value)
                node.fields[name] = shown
                summary.append(f"{name}: {shown}")
                continue
            if shape.kind is TypeKind.STRUCT_PTR and shape.target == struct_type:
                self_refs.append(name)
            order_idx = order.index(name) if name in order else 0
            self._pointer_field(
                node, name, decl=decl, value=value, shape=shape, order_idx=order_idx, wave=wave
            )

        label = " · ".join(summary[:2]) if summary else struct_type.removeprefix("struct ")
        if wave.state.references.get(addr, 0) > 0:
            block.last_seen_step = wave.step.step
        block.fields = dict(node.fields)
        block.label = label
        block.self_ref_order = list(self_refs)
        block.edges = node.out_edges
        if not poisoned:
            block.observed_clean = True

        pointing = wave.state.pointers.get(addr, [])
        wave.state.nodes.append(
            GraphNode(
                id=addr,
                type=struct_type,
                c_type=struct_type,
                label=label,
                fields=node.fields,
                is_active=bool(pointing),
                pointers=list(pointing),
                self_ref_order=self_refs,
            )
        )

    def _sister_scalars(
        self, raw_fields: dict[str, str], field_types: dict[str, str]
    ) -> dict[str, int]:
        """Integer fields of the struct: candidate lengths for its buffers."""
        sisters: dict[str, int] = {}
        for name, value in raw_fields.items():
            if (
                value.startswith("{")
                or self.ins.types.field_shape(field_types.get(name, ""), value).is_pointer
            ):
                continue
            parsed = parse_scalar(value)
            if isinstance(parsed, int) and not isinstance(parsed, bool):
                sisters[name] = parsed
        return sisters

    def _pointer_field(
        self,
        node: _Node,
        name: str,
        *,
        decl: str,
        value: str,
        shape: FieldShape,
        order_idx: int,
        wave: _Wave,
    ) -> None:
        ins = self.ins
        target = _pointer_target(value)
        if target is None:
            node.fields[name] = NULL_FIELD
            return
        node.fields[name] = target
        if not is_valid_heap_or_data_address(target):
            return

        if shape.kind is TypeKind.STRUCT_PTR_ARRAY or "**" in decl:
            self._table_field(node, name, decl, shape, target, wave=wave)
            return

        if shape.kind is TypeKind.PRIMITIVE_PTR:
            if not ins.heap.is_released(target):
                length = ins.bounds.infer(
                    wave.step.ctx, name, node.sisters, wave.frame.scalars, target
                )
                if length and 1 <= length <= ins.settings.max_struct_buffer_elements:
                    expr = typed_slice_expr(shape.target, target, length)
                    wave.buffers.append(
                        _PendingBuffer(node.owner, name, shape.target, length, node.sisters, expr)
                    )
            return

        target_type = (
            shape.target
            if shape.kind is TypeKind.STRUCT_PTR
            else ins.types.struct_target(decl, node.struct_type)
        )
        if not ins.types.has_struct_links(target_type) and node.sisters:
            snap = self.struct_arrays.read(
                wave.step,
                owner=node.owner,
                field=name,
                base_addr=target,
                elem_type=target_type,
                is_pointer_array=False,
                sister_scalars=node.sisters,
                leaf_scalars=wave.frame.leaf_scalars,
                all_scalars=wave.frame.scalars,
            )
            if snap is not None and len(snap.elements) > 1:
                wave.state.embedded.append(snap)
                return

        if target != node.addr:
            edge = GraphEdge(source=node.addr, target=target, label=name, field_order_idx=order_idx)
            wave.link(edge, node.out_edges)
        ins.heap.ensure(target, target_type, wave.step.step)
        wave.enqueue(target, target_type, f"{node.owner}->{name}")

    def _aggregate_field(self, node: _Node, name: str, decl: str, value: str, wave: _Wave) -> None:
        """An embedded fixed array (``int vals[4]``, ``struct E *adj[8]``) or nested struct."""
        ins = self.ins
        elem_decl = array_element_type(decl)
        if elem_decl is None:
            if "{" in decl or ins.types.resolve(decl).kind is TypeKind.STRUCT_VAL:
                node.fields[name] = value
                return
            elem_decl = decl.rstrip("*").strip()
        items = parse_gdb_array(value, max_elems=ins.settings.max_struct_buffer_elements)
        elem = ins.types.resolve(elem_decl)

        if elem.kind is TypeKind.STRUCT_PTR:
            heads: list[str | None] = []
            for idx, item in enumerate(items):
                sub = _pointer_target(str(item))
                if not sub or not is_valid_heap_or_data_address(sub):
                    heads.append(None)
                    continue
                heads.append(sub)
                label = f"{name}[{idx}]"
                edge = GraphEdge(source=node.addr, target=sub, label=label, field_order_idx=idx)
                wave.link(edge, node.out_edges)
                ins.heap.ensure(sub, elem.target, wave.step.step)
                wave.enqueue(sub, elem.target, f"{node.owner}->{label}")
            node.fields[name] = f"ptr[{len(items)}] ({sum(1 for h in heads if h)} active)"
            if ins.types.has_struct_links(elem.target):
                count = next(iter(node.sisters.values()), len(items))
                ins.containers.register(node.addr, count, heads, elem.target)
            return
        if "*" in elem_decl:
            live = sum(1 for item in items if extract_hex_address(str(item)))
            node.fields[name] = f"ptr[{len(items)}] ({live} active)"
            return
        if not items:
            return
        if elem.kind is TypeKind.STRUCT_VAL:
            node.fields[name] = value
            return
        elements = [x if isinstance(x, str) else format_scalar_val(x) for x in items]
        node.fields[name] = elements
        wave.state.embedded.append(
            ArraySnapshot(
                name=f"{node.owner}->{name}",
                type=elem_decl or "int",
                element_type=elem_decl or "int",
                capacity=len(elements),
                elements=elements,
                active_indices=ins.cursors.struct_buffer_indices(
                    wave.step.ctx,
                    owner=node.owner,
                    field=name,
                    sister_scalars=node.sisters,
                    frame_scalars=wave.frame.leaf_scalars,
                    array_len=len(elements),
                ),
            )
        )

    def _table_field(
        self, node: _Node, name: str, decl: str, shape: FieldShape, target: str, *, wave: _Wave
    ) -> None:
        """A ``S **`` member: a vertex table / bucket array, or a pointer array of values."""
        ins = self.ins
        elem_struct = (
            shape.target
            if shape.kind is TypeKind.STRUCT_PTR_ARRAY
            else ins.types.struct_target(decl.replace("*", ""), shape.target)
        )
        if ins.types.has_struct_links(elem_struct):
            length = ins.bounds.infer(wave.step.ctx, name, node.sisters, wave.frame.scalars, target)
            if not length or not 1 <= length <= ins.settings.max_struct_buffer_elements:
                return
            if ins.heap.is_released(target):
                ins.containers.register(node.addr, length, [None] * length, elem_struct)
                node.fields[name] = f"ptr[{length}] (freed)"
                return
            wave.tables.append(
                _PendingTable(
                    node.addr, node.owner, name, elem_struct, length, target, node.out_edges
                )
            )
            return
        if ins.heap.is_released(target):
            return
        snap = self.struct_arrays.read(
            wave.step,
            owner=node.owner,
            field=name,
            base_addr=target,
            elem_type=elem_struct,
            is_pointer_array=True,
            sister_scalars=node.sisters,
            leaf_scalars=wave.frame.leaf_scalars,
            all_scalars=wave.frame.scalars,
        )
        if snap is not None:
            wave.state.embedded.append(snap)

    # ------------------------------------------------------------------ deferred reads
    def _read_pending(self, wave: _Wave) -> None:
        ins = self.ins
        table_exprs = [pointer_slice_expr(t.target_addr, t.length) for t in wave.tables]
        values = ins.evaluator.evaluate_many([*table_exprs, *(b.expr for b in wave.buffers)])
        nodes_by_id = {n.id: n for n in wave.state.nodes}

        for table, expr in zip(wave.tables, table_exprs, strict=True):
            heads = parse_address_slots(values.get(expr), table.length)
            if not heads:
                continue
            active = 0
            for idx, head in enumerate(heads):
                if head is None:
                    continue
                if not ins.heap.is_released(head):
                    active += 1
                label = f"{table.field}[{idx}]"
                edge = GraphEdge(
                    source=table.owner_addr, target=head, label=label, field_order_idx=idx
                )
                wave.link(edge, table.out_edges)
                ins.heap.ensure(head, table.elem_type, wave.step.step)
                wave.enqueue(head, table.elem_type, f"{table.owner_path}->{label}")
            summary = f"ptr[{table.length}] ({active} active)"
            owner_node = nodes_by_id.get(table.owner_addr)
            if owner_node is not None:
                owner_node.fields[table.field] = summary
            block = ins.heap.get(table.owner_addr)
            if block is not None:
                block.fields[table.field] = summary
            ins.containers.register(table.owner_addr, table.length, heads, table.elem_type)

        for buf in wave.buffers:
            raw = values.get(buf.expr)
            if not raw:
                continue
            items = parse_gdb_array(raw, buf.length)[: buf.length]
            elements = [format_scalar_val(x) for x in items]
            if not elements:
                continue
            wave.state.embedded.append(
                ArraySnapshot(
                    name=f"{buf.owner_path}->{buf.field}",
                    type=buf.elem_type,
                    element_type=buf.elem_type,
                    capacity=buf.length,
                    elements=elements,
                    active_indices=ins.cursors.struct_buffer_indices(
                        wave.step.ctx,
                        owner=buf.owner_path,
                        field=buf.field,
                        sister_scalars=buf.sisters,
                        frame_scalars=wave.frame.leaf_scalars,
                        array_len=len(elements),
                    ),
                )
            )
