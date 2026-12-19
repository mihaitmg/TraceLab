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

Along the way the crawl records the words it decoded per visited container and
the first path that reached each address (see :mod:`tracelab.inspect.crawl_state`),
the typed evidence the leak detector judges reachability from.
"""

from __future__ import annotations

import logging
from typing import Any

from tracelab.analysis.c_lexicon import is_system_or_runtime_symbol
from tracelab.contracts.snapshot import ArraySnapshot, GraphEdge, GraphNode, GraphSnapshot
from tracelab.dwarf.ptype_parser import array_base_type, array_element_type, array_length
from tracelab.dwarf.type_resolver import FieldShape, TypeKind
from tracelab.gdb.errors import TraceAbort
from tracelab.gdb.mi_values import (
    Scalar,
    format_scalar_val,
    parse_gdb_array,
    parse_scalar,
)
from tracelab.heap.address_space import (
    MIN_DATA_ADDRESS,
    extract_hex_address,
    is_explicit_null,
    is_null_or_invalid_address,
    is_valid_heap_or_data_address,
)
from tracelab.heap.lifecycle import UNKNOWN_BLOCK_TYPE, BlockState
from tracelab.inspect.array_reads import StructArrayReader, typed_slice_expr
from tracelab.inspect.classifier import ClassifiedFrame, display_name
from tracelab.inspect.context import Inspectors, StepFrame
from tracelab.inspect.crawl_reads import read_pending
from tracelab.inspect.crawl_state import (
    CrawlResult,
    CrawlState,
    Node,
    PendingBuffer,
    PendingTable,
    Wave,
    WorkItem,
)
from tracelab.inspect.freed_chunks import shows_free_list_metadata
from tracelab.inspect.struct_reads import StructReads

logger = logging.getLogger(__name__)

NULL_FIELD = "NULL"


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


class PointerCrawler:
    def __init__(self, ins: Inspectors) -> None:
        self.ins = ins
        self.struct_arrays = StructArrayReader(ins)

    # ------------------------------------------------------------------ entry
    def crawl(self, frame: ClassifiedFrame, step: StepFrame) -> CrawlResult:
        state = CrawlState()
        reads = StructReads(self.ins)
        frontier = self._seed(frame, step, state)
        cap = self.ins.settings.max_graph_nodes
        while frontier and len(state.nodes) < cap:
            room = cap - len(state.nodes)
            wave = Wave(frame, step, state, reads)
            self._expand(frontier[:room], wave, room)
            frontier = frontier[room:] + wave.frontier

        emitted = state.emitted
        edges = [e for e in state.edges if e.source in emitted and e.target in emitted]
        self.ins.heap.purge_unreferenced(step.step, state.references)
        return CrawlResult(
            GraphSnapshot(nodes=state.nodes, edges=edges),
            state.embedded,
            state.references,
            decoded=state.decoded,
            holders=state.resolve_holders(),
            truncated=any(addr not in emitted for addr, _, _ in frontier),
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
                state.hold(addr, shown)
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
    def _expand(self, batch: list[WorkItem], wave: Wave, room: int) -> None:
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

        values = wave.reads.read(candidates, room)
        for addr, struct_type, owner in candidates:
            raw_fields = values.get(addr)
            if not raw_fields:
                continue
            try:
                self._visit(addr, struct_type, owner, raw_fields, wave)
            except TraceAbort:
                raise
            except Exception:  # one unreadable node never aborts the crawl
                logger.debug("cannot expand node %s", addr, exc_info=True)
                wave.state.incomplete(addr)  # its words stop where the visit failed
        if wave.tables or wave.buffers:
            read_pending(ins, wave)

    def _emit_freed(self, addr: str, struct_type: str, owner: str, wave: Wave) -> None:
        heap = self.ins.heap
        block = heap.get(addr)
        wave.state.emitted.add(addr)
        saved_type = block.type if block and block.type != UNKNOWN_BLOCK_TYPE else struct_type
        wave.state.nodes.append(wave.state.freed_node(addr, saved_type, block))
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

    # ------------------------------------------------------------------ one node
    def _visit(
        self, addr: str, struct_type: str, owner: str, raw_fields: dict[str, str], wave: Wave
    ) -> None:
        ins = self.ins
        wave.state.emitted.add(addr)
        field_types = ins.types.struct_fields(struct_type)
        block = ins.heap.ensure(addr, struct_type, wave.step.step)

        poisoned = shows_free_list_metadata(ins, block, struct_type, raw_fields)
        if poisoned and block.observed_clean:
            if block.state is BlockState.ALLOCATED and block.size is not None:
                ins.heap.mark_inexact(
                    f"tracked block {addr} was freed out of sight (tcache metadata)"
                )
            ins.heap.mark_freed(addr, wave.step.step, via="tcache")
            wave.state.nodes.append(wave.state.freed_node(addr, struct_type, block))
            return

        node = Node(
            addr, struct_type, owner, field_types, self._sister_scalars(raw_fields, field_types)
        )
        wave.state.block(addr).words.extend(node.sisters.values())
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
        block.last_members = raw_fields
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
                allocation=block.allocation,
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
        node: Node,
        name: str,
        *,
        decl: str,
        value: str,
        shape: FieldShape,
        order_idx: int,
        wave: Wave,
    ) -> None:
        ins = self.ins
        target = _pointer_target(value)
        if target is None:
            node.fields[name] = NULL_FIELD
            return
        node.fields[name] = target
        wave.state.word(node.addr, int(target, 16))
        if ins.types.points_at_pointers(decl):  # an unknown or empty type counts too
            wave.state.aimed(node.addr, int(target, 16))
        wave.state.refer(node.addr, target, name)
        if not is_valid_heap_or_data_address(target):
            if int(target, 16) >= MIN_DATA_ADDRESS:  # an mmap-ed block or a deep stack
                wave.state.incomplete(node.addr)  # whatever it holds stays unread
            return

        if not decl or any(mark in decl for mark in "([{"):
            return  # rows, code, an untagged struct: no type name to read the target by

        table_of = (
            shape.target
            if shape.kind is TypeKind.STRUCT_PTR_ARRAY
            else ins.types.pointee_aggregate(decl, 2)
        )
        if table_of is not None:
            self._table_field(node, name, table_of, target, wave=wave)
            return

        if shape.kind is TypeKind.PRIMITIVE_PTR:
            if not ins.heap.is_released(target):
                cap = ins.settings.max_struct_buffer_elements
                proven = ins.buffer_sizes.length(target, shape.target, name)
                if proven is not None:
                    length: int | None = min(proven, cap)  # a long block shows its head
                else:
                    length = ins.bounds.infer(
                        wave.step.ctx, name, node.sisters, wave.frame.scalars, target
                    )
                if length and 1 <= length <= cap:
                    expr = typed_slice_expr(shape.target, target, length)
                    wave.buffers.append(
                        PendingBuffer(
                            node.addr, node.owner, name, shape.target, length, node.sisters, expr
                        )
                    )
            return

        target_type = (
            shape.target
            if shape.kind is TypeKind.STRUCT_PTR
            else ins.types.pointee_aggregate(decl, 1)
        )
        if target_type is None:
            return  # ``void *``, ``enum E *``, ``int **``, ``S ***``: no struct is there to read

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

    def _aggregate_field(self, node: Node, name: str, decl: str, value: str, wave: Wave) -> None:
        """An embedded fixed array (``int vals[4]``, ``struct E *adj[8]``) or nested struct."""
        ins = self.ins
        decl = ins.types.spelled_array(decl)
        inner = ins.types.pointer_nesting(array_base_type(decl))
        if inner is not None and inner >= 1:  # a struct/union value holding a pointer, or unknown
            wave.state.incomplete(node.addr)
        elem_decl = array_element_type(decl)
        if elem_decl is None:
            if "{" in decl or ins.types.resolve(decl).kind is TypeKind.STRUCT_VAL:
                node.fields[name] = value
                return
            elem_decl = decl.rstrip("*").strip()
        items = self._embedded_items(node, name, decl, value, inner=inner, state=wave.state)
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

    def _embedded_items(
        self, node: Node, name: str, decl: str, value: str, *, inner: int | None, state: CrawlState
    ) -> list[Scalar]:
        """Items of an embedded array; its integers and pointer targets are words of ``node``,
        and targets of an element type that may lead to pointers are aimed words."""
        cap = self.ins.settings.max_struct_buffer_elements
        items = parse_gdb_array(value, max_elems=cap)
        declared = array_length(decl)
        capped = (declared > cap) if declared is not None else (len(items) >= cap)
        if capped:
            state.incomplete(node.addr)
        aimed = self.ins.types.points_at_pointers(array_base_type(decl))
        for idx, item in enumerate(items):
            if isinstance(item, int):
                state.word(node.addr, item)
            elif isinstance(item, str) and item.startswith("{"):
                if inner == 0:  # rows of pointers are not decoded one by one
                    state.incomplete(node.addr)
            elif isinstance(item, str) and (target := _pointer_target(item)) is not None:
                state.word(node.addr, int(target, 16))
                if aimed:
                    state.aimed(node.addr, int(target, 16))
                if inner == 0:
                    state.refer(node.addr, target, f"{name}[{idx}]")
        return items

    def _table_field(
        self, node: Node, name: str, elem_struct: str, target: str, *, wave: Wave
    ) -> None:
        """A ``S **`` member (``S`` a struct or union): a vertex table / bucket array, or a
        pointer array of values."""
        ins = self.ins
        if ins.types.has_struct_links(elem_struct):
            length = ins.bounds.infer(wave.step.ctx, name, node.sisters, wave.frame.scalars, target)
            if not length or not 1 <= length <= ins.settings.max_struct_buffer_elements:
                wave.state.incomplete(node.addr)  # its slots stay unknown
                return
            if ins.heap.is_released(target):
                ins.containers.register(node.addr, length, [None] * length, elem_struct)
                node.fields[name] = f"ptr[{length}] (freed)"
                return
            wave.tables.append(
                PendingTable(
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
        if snap is None:
            wave.state.incomplete(node.addr)
        else:
            wave.state.embedded.append(snap)
