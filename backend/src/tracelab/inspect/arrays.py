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
from collections.abc import Mapping
from collections.abc import Set as AbstractSet
from dataclasses import dataclass

from tracelab.analysis.buffer_bounds import allocation_size_identifiers
from tracelab.analysis.context import IntEvaluator, StopContext, bind_to_scalars
from tracelab.contracts.snapshot import (
    ArrayElement,
    ArraySnapshot,
    CompoundElement,
    MatrixAccess,
    Scalar,
)
from tracelab.dwarf.type_resolver import TypeKind
from tracelab.gdb.errors import TraceAbort
from tracelab.gdb.mi_values import (
    format_scalar_val,
    parse_gdb_array,
    parse_gdb_struct_body,
    parse_scalar,
)
from tracelab.heap.address_space import (
    extract_hex_address,
    is_null_or_invalid_address,
    is_valid_heap_or_data_address,
)
from tracelab.inspect.classifier import ClassifiedFrame, FixedArrayVar, PointerVar
from tracelab.inspect.context import Inspectors, StepFrame

logger = logging.getLogger(__name__)


def serialize_compound(raw_struct: str, address: str | None = None) -> CompoundElement | None:
    """Scalar fields of one struct value (pointer fields are left out)."""
    raw_fields = parse_gdb_struct_body(raw_struct)
    pairs: list[tuple[str, Scalar]] = []
    for key, raw in raw_fields.items():
        if extract_hex_address(raw) or raw.startswith("{"):
            continue
        pairs.append((key, format_scalar_val(parse_scalar(raw))))
    if not pairs:
        return None
    first_key, first_val = pairs[0]
    return CompoundElement(
        fields=dict(pairs),
        label=", ".join(f"{k}: {v}" for k, v in pairs),
        value=pairs[-1][1],
        secondary=f"{first_key}={first_val}",
        address=address,
    )


def parse_address_slots(raw: str | None, length: int) -> list[str | None]:
    """``{0x405, 0x0, ...}`` -> live addresses (``None`` for NULL / invalid slots)."""
    if not raw:
        return []
    slots: list[str | None] = []
    for item in parse_gdb_array(raw, max_elems=length):
        text = str(item)
        addr = None if is_null_or_invalid_address(text) else extract_hex_address(text)
        slots.append(addr if addr and is_valid_heap_or_data_address(addr) else None)
    return slots


def pointer_slice_expr(address: str, length: int) -> str:
    return f"*(void *[{length}]*)({address})"


def align_matrix_rows(row_count: int, readable: Mapping[int, list[Scalar]]) -> list[list[Scalar]]:
    """Rows of a ``T **`` matrix at their real indices.

    A slot whose row pointer is NULL, freed (``free(grid[r])``) or not yet allocated
    becomes an empty row instead of letting the next live row slide into its index.
    """
    return [list(readable.get(i, [])) for i in range(row_count)]


def guard_matrix_access(
    access: MatrixAccess | None, missing_rows: AbstractSet[int]
) -> MatrixAccess | None:
    """Drop an access whose row has no readable block: there is no cell to target."""
    if access is None or access.row_val is None or access.row_val not in missing_rows:
        return access
    return None


def typed_slice_expr(elem_type: str, address: str, length: int) -> str:
    return f"*({elem_type}[{length}]*)({address})"


@dataclass(frozen=True, slots=True)
class FrameView:
    """Where an array's cursors are resolved: the frame that owns it."""

    ctx: StopContext
    scalars: Mapping[str, int]
    evaluate: IntEvaluator
    depth: int
    """Index into ``call_stack`` (outermost = 0)."""


def frame_view(
    frame: ClassifiedFrame, step: StepFrame, level: int, evaluate: IntEvaluator
) -> FrameView:
    """The context of the frame ``level`` calls above the leaf (0 = the leaf itself)."""
    depth = max(0, step.ctx.depth - level)
    if level <= 0:
        return FrameView(step.ctx, frame.leaf_scalars, evaluate, step.ctx.depth)
    caller = frame.caller_at(level)
    if caller is None:  # never captured: leaf context, nothing evaluated in the leaf
        return FrameView(step.ctx, frame.scalars, lambda _: None, depth)
    ctx = StopContext(
        func=caller.func,
        line=caller.line or 0,
        call_stack=step.ctx.call_stack[: caller.depth + 1],
    )
    return FrameView(ctx, caller.scalars, bind_to_scalars(evaluate, caller.scalars), depth)


class StructArrayReader:
    """Reads a buffer of structs (or of struct pointers) reached through a pointer."""

    def __init__(self, ins: Inspectors) -> None:
        self.ins = ins

    def read(
        self,
        step: StepFrame,
        *,
        owner: str,
        field: str,
        base_addr: str,
        elem_type: str,
        is_pointer_array: bool,
        sister_scalars: Mapping[str, int],
        leaf_scalars: Mapping[str, int],
        all_scalars: Mapping[str, int],
        length: int | None = None,
    ) -> ArraySnapshot | None:
        """``length`` is a slot count proven by the caller; ``None`` infers one."""
        ins = self.ins
        if not is_valid_heap_or_data_address(base_addr) or ins.heap.is_released(base_addr):
            return None  # a freed buffer is allocator memory: its card replays the ledger
        lookup = field or owner
        if length is None:
            length = ins.bounds.infer(step.ctx, lookup, sister_scalars, all_scalars, base_addr)
        if not length or not 1 <= length <= ins.settings.max_struct_buffer_elements:
            return None

        elements: list[ArrayElement] = []
        if is_pointer_array:
            slots = parse_address_slots(
                ins.evaluator.evaluate(pointer_slice_expr(base_addr, length)), length
            )
            live = [a for a in slots if a and not ins.heap.is_released(a)]
            derefs = {a: ins.types.deref_expr(elem_type, a) for a in live}
            values = ins.evaluator.evaluate_many(derefs.values())
            for addr, expr in derefs.items():
                raw = values.get(expr)
                record = serialize_compound(raw, addr) if raw else None
                if record is not None:
                    elements.append(record)
        else:
            raw = ins.evaluator.evaluate(typed_slice_expr(elem_type, base_addr, length))
            for item in parse_gdb_array(raw or "", max_elems=length):
                if isinstance(item, str) and item.startswith("{"):
                    record = serialize_compound(item)
                    if record is not None:
                        elements.append(record)
        if not elements:
            return None

        active = ins.cursors.struct_buffer_indices(
            step.ctx,
            owner=owner,
            field=lookup,
            sister_scalars=sister_scalars,
            frame_scalars=leaf_scalars,
            array_len=len(elements),
        )
        short_type = elem_type.removeprefix("struct ").strip() + ("*" if is_pointer_array else "")
        return ArraySnapshot(
            name=f"{owner}->{field}" if field else owner,
            type=short_type,
            element_type=elem_type,
            is_compound=True,
            capacity=length,
            elements=elements,
            active_indices=active,
        )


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
        self._row_alloc_cache: dict[str, list[str]] = {}

    def inspect(self, frame: ClassifiedFrame, step: StepFrame) -> list[ArraySnapshot]:
        out: list[ArraySnapshot] = []
        for passes in (self._struct_tables, self._linear_and_fixed, self._pointer_matrices):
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
                    self._matrix_snapshot(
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

    # ------------------------------------------------------------------ T ** matrices
    def row_alloc_candidates(self, leaf: str) -> list[str]:
        """Identifiers sizing ``m[i] = malloc(cols * ...)`` row allocations."""
        cached = self._row_alloc_cache.get(leaf)
        if cached is None:
            cached = allocation_size_identifiers(self.ins.source.code_text, leaf, rows=True)
            self._row_alloc_cache[leaf] = cached
        return cached

    def _column_count(
        self, frame: ClassifiedFrame, step: StepFrame, mat: PointerVar, rows: int, row0: str
    ) -> int:
        ins = self.ins
        proven = ins.buffer_sizes.length(row0, mat.target, mat.name)
        if proven is not None:  # the row block's own size, even a proven 0
            return min(proven, ins.settings.max_matrix_dim)
        known = ins.bounds.known_length(row0)
        if known:
            return min(known, ins.settings.max_matrix_dim)
        cursors = ins.cursors.proven_indices(step.ctx.func, mat.name, step.ctx.line)
        for cand in self.row_alloc_candidates(mat.name):
            value = frame.scalars.get(cand)
            if value is not None and value >= 1:  # an allocation size, even if subscripted
                return min(value, ins.settings.max_matrix_dim)
        non_cursor = [
            v
            for k, v in frame.scalars.items()
            if k not in cursors and 1 <= v <= ins.settings.max_matrix_dim
        ]
        return non_cursor[-1] if non_cursor else rows

    def _row_widths(
        self, mat: PointerVar, live: list[tuple[int, str]], cols: int
    ) -> dict[int, int]:
        """Each live row's own proven length (a jagged row is never over-read into the
        next block); the shared ``cols`` only where the ledger proves nothing."""
        ins = self.ins
        widths: dict[int, int] = {}
        for idx, addr in live:
            own = ins.buffer_sizes.length(addr, mat.target, mat.name)
            widths[idx] = cols if own is None else min(own, ins.settings.max_matrix_dim)
        return widths

    def _pointer_matrices(self, frame: ClassifiedFrame, step: StepFrame) -> list[ArraySnapshot]:
        ins = self.ins
        out: list[ArraySnapshot] = []
        for mat in frame.pointer_matrices:
            if ins.heap.is_released(mat.address):
                continue  # allocator memory: a length remembered while live is stale
            rows_len = ins.buffer_sizes.length(mat.address, f"{mat.target} *", mat.name)
            if rows_len is None:
                rows_len = ins.bounds.infer(step.ctx, mat.name, {}, frame.scalars, mat.address)
            if not rows_len or not 1 <= rows_len <= ins.settings.max_matrix_dim:
                continue
            row_ptrs = parse_address_slots(
                ins.evaluator.evaluate(pointer_slice_expr(mat.address, rows_len)), rows_len
            )
            live = [
                (i, a)
                for i, a in enumerate(row_ptrs)
                if a and not is_null_or_invalid_address(a) and not ins.heap.is_released(a)
            ]
            if not live:
                continue
            cols = self._column_count(frame, step, mat, rows_len, live[0][1])
            ins.bounds.remember(live[0][1], cols)
            widths = self._row_widths(mat, live, cols)
            row_exprs = {
                i: typed_slice_expr(mat.target, a, widths[i]) for i, a in live if widths[i]
            }
            values = ins.evaluator.evaluate_many(row_exprs.values())
            readable: dict[int, list[Scalar]] = {}
            for idx, expr in row_exprs.items():
                raw = values.get(expr)
                if raw:
                    readable[idx] = [
                        format_scalar_val(x) for x in parse_gdb_array(raw, widths[idx])
                    ]
            if readable:
                cols = max(widths[i] for i in readable)  # a triangle is as wide as its last row
                rows = align_matrix_rows(rows_len, readable)
                out.append(
                    self._matrix_snapshot(
                        frame,
                        step,
                        name=mat.name,
                        elem_type=mat.target,
                        rows=rows,
                        cols=cols,
                        level=mat.frame_level,
                        missing_rows={i for i in range(rows_len) if i not in readable},
                    )
                )
        return out

    def _matrix_snapshot(
        self,
        frame: ClassifiedFrame,
        step: StepFrame,
        *,
        name: str,
        elem_type: str,
        rows: list[list[Scalar]],
        cols: int,
        level: int,
        missing_rows: AbstractSet[int] = frozenset(),
    ) -> ArraySnapshot:
        view = frame_view(frame, step, level, self.ins.evaluator.evaluate_int)
        access, ordered = self.ins.matrices.resolve(
            view.ctx,
            name,
            num_rows=len(rows),
            num_cols=cols,
            scalars=view.scalars,
            evaluate=view.evaluate,
        )
        access = guard_matrix_access(access, missing_rows)
        return ArraySnapshot(
            name=name,
            type=f"{elem_type}[{len(rows)}][{cols}]",
            kind="matrix",
            element_type=elem_type,
            capacity=len(rows) * cols,
            dimensions=[len(rows), cols],
            rows=rows,
            access=access,
            active_indices=ordered,
            frame_depth=view.depth,
        )
