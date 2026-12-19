"""Passes 1.5 and 2: struct pointer tables, 1D arrays, compound arrays and matrices.

* ``S **`` tables whose element struct links to other structs become logical
  vertex tables (each slot is a graph root ``table[i]``); tables of plain value
  structs become compound arrays.
* Fixed arrays, heap buffers (length proven by the heap ledger, else inferred
  syntactically) and fixed 2D matrices are read in one batched round trip.
* ``T **`` row-pointer matrices read their row pointers, then every row, each
  in one batch. (The legacy engine silently dropped these: it reused a column
  count left over from the fixed-matrix loop.)
* Table slots, matrix rows and matrix columns are counted from the heap ledger
  like heap buffers (``malloc(3 * sizeof(int *))``, ``calloc(SIZE, ...)``), and
  inferred syntactically only where the ledger proves nothing.

Every snapshot records the frame that owns it (``frame_depth``). A caller's array
resolves its cursors and matrix access in that caller's context: its suspended
line, its own scalars, and expressions bound to them (``dp[i - 1][j]`` in
``main`` while ``min()`` runs).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from tracelab.contracts.snapshot import ArrayElement, ArraySnapshot, Scalar
from tracelab.dwarf.type_resolver import TypeKind
from tracelab.gdb.errors import TraceAbort
from tracelab.gdb.mi_values import format_scalar_val, parse_gdb_array
from tracelab.inspect.array_reads import (
    StructArrayReader,
    frame_view,
    parse_address_slots,
    pointer_slice_expr,
    serialize_compound,
    typed_slice_expr,
)
from tracelab.inspect.classifier import ClassifiedFrame, FixedArrayVar, PointerVar
from tracelab.inspect.context import Inspectors, StepFrame
from tracelab.inspect.matrix_reads import MatrixReader

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _ArraySpec:
    name: str
    expr: str
    elem_type: str
    length: int
    compound_type: str | None
    frame_level: int


class ArrayInspector:
    def __init__(self, ins: Inspectors) -> None:
        self.ins = ins
        self.struct_arrays = StructArrayReader(ins)
        self.matrix_reader = MatrixReader(ins)

    def inspect(self, frame: ClassifiedFrame, step: StepFrame) -> list[ArraySnapshot]:
        out: list[ArraySnapshot] = []
        for passes in (
            self._struct_tables,
            self._linear_and_fixed,
            self.matrix_reader.pointer_matrices,
        ):
            try:
                out.extend(passes(frame, step))
            except TraceAbort:
                raise
            except Exception:  # a failed pass drops its arrays, never the snapshot
                logger.debug("array pass %s failed", passes.__name__, exc_info=True)
        return out

    # ------------------------------------------------------------------ pass 1.5
    def _struct_tables(self, frame: ClassifiedFrame, step: StepFrame) -> list[ArraySnapshot]:
        ins = self.ins
        out: list[ArraySnapshot] = []
        linked: list[tuple[PointerVar, int]] = []
        for table in frame.struct_tables:
            if ins.heap.is_released(table.address):
                continue  # allocator memory: a length remembered while live is stale
            length = ins.buffer_sizes.length(table.address, f"{table.target} *", table.name)
            if length is None:
                length = ins.bounds.infer(step.ctx, table.name, {}, frame.scalars, table.address)
            if not length or not 1 <= length <= ins.settings.max_struct_buffer_elements:
                continue
            if ins.types.has_struct_links(table.target):
                linked.append((table, length))
                continue
            snap = self.struct_arrays.read(
                step,
                owner=table.name,
                field="",
                base_addr=table.address,
                elem_type=table.target,
                is_pointer_array=True,
                sister_scalars={},
                leaf_scalars=frame.leaf_scalars,
                all_scalars=frame.scalars,
                length=length,
            )
            if snap is not None:
                snap.frame_depth = max(0, step.ctx.depth - table.frame_level)
                out.append(snap)

        if linked:
            exprs = {t.address: pointer_slice_expr(t.address, n) for t, n in linked}
            values = ins.evaluator.evaluate_many(exprs.values())
            for table, length in linked:
                heads = parse_address_slots(values.get(exprs[table.address]), length)
                self._register_heads(frame, step, table, table.target, heads)
                ins.containers.register(table.address, length, heads, table.target)
        return out

    def _register_heads(
        self,
        frame: ClassifiedFrame,
        step: StepFrame,
        table: PointerVar | FixedArrayVar,
        elem_type: str,
        heads: list[str | None],
    ) -> None:
        frame.root_levels.setdefault(table.name, table.frame_level)
        for idx, addr in enumerate(heads):
            if addr is None:
                continue
            frame.struct_roots[f"{table.name}[{idx}]"] = (addr, elem_type)
            self.ins.heap.ensure(addr, elem_type, step.step)

    # ------------------------------------------------------------------ pass 2
    def _linear_and_fixed(self, frame: ClassifiedFrame, step: StepFrame) -> list[ArraySnapshot]:
        ins = self.ins
        specs: list[_ArraySpec] = []
        seen: set[str] = set()
        stack_tables: list[tuple[FixedArrayVar, str]] = []

        for arr in frame.arrays:
            if arr.name in seen:
                continue
            seen.add(arr.name)
            info = ins.types.resolve(arr.elem_type)
            if info.kind is TypeKind.STRUCT_PTR:
                stack_tables.append((arr, info.target))
            compound = (
                info.target
                if info.kind is TypeKind.STRUCT_VAL and not ins.types.has_struct_links(info.target)
                else None
            )
            specs.append(
                _ArraySpec(arr.name, arr.expr, arr.elem_type, arr.length, compound, arr.frame_level)
            )

        for buf in frame.buffers:
            if buf.name in seen or ins.heap.is_released(buf.address):
                continue
            if buf.frame_level and buf.name in frame.locals:
                continue  # a caller buffer shadowed by a leaf local of the same name
            cap = ins.settings.max_array_elements
            proven = ins.buffer_sizes.length(buf.address, buf.target, buf.name)
            if proven is not None:
                length: int | None = min(proven, cap)  # a long block shows its head
            else:
                length = ins.bounds.infer(step.ctx, buf.name, {}, frame.scalars, buf.address)
            if not length or not 1 <= length <= cap:
                continue
            seen.add(buf.name)
            expr = typed_slice_expr(buf.target, buf.address, length)
            specs.append(_ArraySpec(buf.name, expr, buf.target, length, None, buf.frame_level))

        exprs = [s.expr for s in specs] + [m.expr for m in frame.matrices]
        values = ins.evaluator.evaluate_many(exprs) if exprs else {}

        out: list[ArraySnapshot] = []
        for spec in specs:
            raw = values.get(spec.expr)
            if not raw:
                continue
            items = parse_gdb_array(raw, max_elems=spec.length)[: spec.length]
            view = frame_view(frame, step, spec.frame_level, ins.evaluator.evaluate_int)
            elements: list[ArrayElement]
            if spec.compound_type is not None:
                elements = [
                    rec
                    for item in items
                    if isinstance(item, str) and item.startswith("{")
                    if (rec := serialize_compound(item)) is not None
                ]
            else:
                elements = [format_scalar_val(x) for x in items]
            if not elements:
                continue
            out.append(
                ArraySnapshot(
                    name=spec.name,
                    type=spec.elem_type,
                    element_type=spec.compound_type or spec.elem_type,
                    is_compound=spec.compound_type is not None,
                    capacity=spec.length,
                    elements=elements,
                    active_indices=ins.cursors.active_indices(
                        view.ctx, spec.name, view.scalars, len(elements)
                    ),
                    frame_depth=view.depth,
                )
            )

        for arr, elem_struct in stack_tables:
            heads = parse_address_slots(values.get(arr.expr), arr.length)
            if any(heads):
                self._register_heads(frame, step, arr, elem_struct, heads)
                if ins.types.has_struct_links(elem_struct) and arr.frame_level == 0:
                    owner = ins.stack_addresses.get((step.ctx.depth, step.ctx.func, arr.name))
                    if owner:
                        ins.containers.register(owner, arr.length, heads, elem_struct)

        for matrix in frame.matrices:
            raw = values.get(matrix.expr)
            if not raw:
                continue
            rows: list[list[Scalar]] = []
            for row in parse_gdb_array(raw, max_elems=matrix.rows):
                if isinstance(row, str) and row.startswith("{"):
                    rows.append(
                        [format_scalar_val(x) for x in parse_gdb_array(row, max_elems=matrix.cols)]
                    )
                elif isinstance(row, int | float):
                    rows.append([format_scalar_val(row)] * matrix.cols)
            if rows:
                out.append(
                    self.matrix_reader.snapshot(
                        frame,
                        step,
                        name=matrix.name,
                        elem_type=matrix.elem_type,
                        rows=rows,
                        cols=matrix.cols,
                        level=matrix.frame_level,
                    )
                )
        return out
