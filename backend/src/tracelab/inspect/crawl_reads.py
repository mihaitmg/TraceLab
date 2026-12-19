"""The second round trip of a crawl level: pointer tables and primitive buffers.

Expanding a BFS level finds ``S **`` tables (vertex tables, bucket arrays) and
``T *`` buffers hanging off its structs. All of them are read in one batch here.
Table slots become edges, the next level's frontier and words of the owning
struct; buffers become embedded arrays whose integers are words of their owner.
"""

from __future__ import annotations

from collections.abc import Mapping

from tracelab.contracts.snapshot import ArraySnapshot, GraphEdge, GraphNode
from tracelab.gdb.mi_values import format_scalar_val, parse_gdb_array
from tracelab.inspect.array_reads import parse_address_slots, pointer_slice_expr
from tracelab.inspect.context import Inspectors
from tracelab.inspect.crawl_state import PendingBuffer, PendingTable, Wave


def read_pending(ins: Inspectors, wave: Wave) -> None:
    table_exprs = [pointer_slice_expr(t.target_addr, t.length) for t in wave.tables]
    values = ins.evaluator.evaluate_many([*table_exprs, *(b.expr for b in wave.buffers)])
    nodes_by_id = {n.id: n for n in wave.state.nodes}
    for table, expr in zip(wave.tables, table_exprs, strict=True):
        _expand_table(ins, wave, table, values.get(expr), nodes_by_id)
    for buf in wave.buffers:
        _embed_buffer(ins, wave, buf, values.get(buf.expr))


def _expand_table(
    ins: Inspectors,
    wave: Wave,
    table: PendingTable,
    raw: str | None,
    nodes_by_id: Mapping[str, GraphNode],
) -> None:
    state = wave.state
    heads = parse_address_slots(raw, table.length)
    if not heads:
        state.incomplete(table.owner_addr)
        return
    active = 0
    for idx, head in enumerate(heads):
        if head is None:
            continue
        state.word(table.owner_addr, int(head, 16))
        state.aimed(table.owner_addr, int(head, 16))
        if not ins.heap.is_released(head):
            active += 1
        label = f"{table.field}[{idx}]"
        state.refer(table.owner_addr, head, label)
        edge = GraphEdge(source=table.owner_addr, target=head, label=label, field_order_idx=idx)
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


def _embed_buffer(ins: Inspectors, wave: Wave, buf: PendingBuffer, raw: str | None) -> None:
    if not raw:
        return
    items = parse_gdb_array(raw, buf.length)[: buf.length]
    wave.state.block(buf.owner_addr).words.extend(x for x in items if isinstance(x, int))
    elements = [format_scalar_val(x) for x in items]
    if not elements:
        return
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
