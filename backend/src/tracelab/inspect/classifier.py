"""Pass 1: sort the scope-filtered frame variables by the shape of their type.

Every pointer is null-guarded before anything else happens to it, so a
``0x0`` such as ``AVLNode *T2 = x->right;`` only ever becomes the local ``"0x0"``
and never a dereference expression. Stack addresses needed later (fixed arrays
and matrices, read through a typed cast once their frame is a caller; stack
structs as graph roots) are resolved in a single batched round trip.

Caller frames keep their own locals and integer scalars (unaffected by shadowing),
so arrays they own resolve cursors and matrix access in their own context.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from tracelab.analysis.pointer_usage import is_scalar_reference_pointer
from tracelab.contracts.snapshot import Scalar
from tracelab.dwarf.array_types import points_at_array
from tracelab.dwarf.ptype_parser import FIXED_2D_ARRAY_RE, FIXED_ARRAY_RE
from tracelab.dwarf.type_resolver import TypeKind
from tracelab.gdb.errors import TraceAbort
from tracelab.gdb.frames import CallerScope, FrameSnapshot, FrameVar
from tracelab.gdb.mi_values import format_scalar_val, parse_scalar
from tracelab.heap.address_space import (
    extract_hex_address,
    is_null_or_invalid_address,
    is_valid_heap_or_data_address,
    is_valid_memory_buffer_address,
)
from tracelab.inspect.context import Inspectors, StepFrame

logger = logging.getLogger(__name__)

NULL_LOCAL = "0x0"


_PATH_ROOT_RE = re.compile(r"^\s*([a-zA-Z_][a-zA-Z0-9_]*)")


def display_name(var_name: str) -> str:
    """``fact#1:node`` -> ``node`` (shadowed caller pointers keep a qualified key)."""
    return var_name.rsplit(":", maxsplit=1)[-1]


def path_root(path: str) -> str:
    """The variable an access path starts from: ``nodes[3]->adj`` -> ``nodes``."""
    match = _PATH_ROOT_RE.match(display_name(path))
    return match.group(1) if match else path


def _pointer_local(raw: str | None) -> str:
    """A pointer local as displayed: its address, or ``0x0`` when it is NULL or invalid."""
    if raw is None or is_null_or_invalid_address(raw):
        return NULL_LOCAL
    return extract_hex_address(raw) or NULL_LOCAL


@dataclass(frozen=True, slots=True)
class FixedArrayVar:
    name: str
    elem_type: str
    length: int
    frame_level: int
    expr: str
    """``name`` for the leaf frame, a typed cast of the cached base address for callers."""


@dataclass(frozen=True, slots=True)
class FixedMatrixVar:
    name: str
    elem_type: str
    rows: int
    """Rows read (capped); the cast in ``expr`` keeps the declared row stride."""
    cols: int
    frame_level: int
    expr: str
    """``name`` for the leaf frame, a typed cast of the cached base address for callers."""


@dataclass(frozen=True, slots=True)
class CallerLocals:
    """A suspended caller frame: its display locals and its own integer scalars."""

    depth: int
    """Index into the call stack (outermost = 0)."""
    level: int
    """Distance from the leaf frame (1 = direct caller)."""
    func: str
    line: int | None
    locals: dict[str, Scalar]
    scalars: dict[str, int]


@dataclass(frozen=True, slots=True)
class PointerVar:
    name: str
    """Display (leaf) name."""
    target: str
    """Primitive element type, or canonical struct type for struct tables."""
    address: str
    frame_level: int
    owner_func: str


@dataclass(slots=True)
class ClassifiedFrame:
    locals: dict[str, Scalar] = field(default_factory=dict)
    scalars: dict[str, int] = field(default_factory=dict)
    """Integer scalars of every visible frame (leaf names win)."""
    leaf_scalars: dict[str, int] = field(default_factory=dict)
    struct_roots: dict[str, tuple[str, str]] = field(default_factory=dict)
    """Root label -> ``(address, struct type)``: struct pointers, stack structs, table slots."""
    arrays: list[FixedArrayVar] = field(default_factory=list)
    matrices: list[FixedMatrixVar] = field(default_factory=list)
    buffers: list[PointerVar] = field(default_factory=list)
    pointer_matrices: list[PointerVar] = field(default_factory=list)
    struct_tables: list[PointerVar] = field(default_factory=list)
    callers: list[CallerLocals] = field(default_factory=list)
    """Caller frames, outermost first."""
    root_levels: dict[str, int] = field(default_factory=dict)
    """Root variable (display name) -> level of the nearest frame holding it."""

    def caller_at(self, level: int) -> CallerLocals | None:
        return next((c for c in self.callers if c.level == level), None)


class FrameClassifier:
    def __init__(self, ins: Inspectors) -> None:
        self.ins = ins

    def classify(self, frame: FrameSnapshot, step: StepFrame) -> ClassifiedFrame:
        out = ClassifiedFrame()
        pending_arrays: list[tuple[tuple[int, str, str], str, int]] = []
        pending_structs: list[tuple[str, str]] = []
        for var in frame.variables:
            try:
                self._classify_var(var, step, out, pending_arrays, pending_structs)
            except TraceAbort:
                raise
            except Exception:  # one odd variable never aborts the snapshot
                logger.debug("cannot classify %s", var.name, exc_info=True)

        if pending_arrays or pending_structs:
            exprs = [expr for _, expr, _ in pending_arrays]
            exprs += [f"&{name}" for name, _ in pending_structs]
            results = self.ins.evaluator.evaluate_many(exprs)
            for key, expr, length in pending_arrays:
                base = extract_hex_address(results.get(expr))
                if base:
                    self.ins.stack_addresses[key] = base
                    if length:
                        self.ins.bounds.remember(base, length)
            for name, struct_type in pending_structs:
                addr = extract_hex_address(results.get(f"&{name}"))
                if addr and is_valid_heap_or_data_address(addr):
                    out.struct_roots[name] = (addr, struct_type)
                    out.root_levels.setdefault(name, 0)
                    out.locals[name] = addr
                    self.ins.stack_addresses[(step.ctx.depth, step.ctx.func, name)] = addr
        out.callers = [self._caller_locals(scope, step) for scope in frame.callers]
        return out

    def _caller_locals(self, scope: CallerScope, step: StepFrame) -> CallerLocals:
        """Display locals of a suspended caller, formatted exactly like the leaf's."""
        locals_: dict[str, Scalar] = {}
        scalars: dict[str, int] = {}
        for var in scope.variables:
            try:
                vtype = var.type.strip()
                if points_at_array(vtype):
                    locals_[var.name] = _pointer_local(var.value)
                    continue
                if "[" in vtype:
                    continue  # arrays and matrices are shown by the array visualizer
                info = self.ins.types.resolve(vtype)
                raw = var.value
                if info.is_pointer:
                    locals_[var.name] = _pointer_local(raw)
                elif info.kind is TypeKind.STRUCT_VAL:
                    addr = self.ins.stack_addresses.get((scope.depth, scope.func, var.name))
                    if addr:
                        locals_[var.name] = addr
                elif raw is not None:
                    parsed = parse_scalar(raw)
                    if isinstance(parsed, int) and not isinstance(parsed, bool):
                        scalars[var.name] = parsed
                        locals_[var.name] = format_scalar_val(parsed)
                    else:
                        locals_[var.name] = parsed
            except TraceAbort:
                raise
            except Exception:
                logger.debug("cannot format caller local %s", var.name, exc_info=True)
        level = step.ctx.depth - scope.depth
        return CallerLocals(scope.depth, level, scope.func, scope.line, locals_, scalars)

    # ------------------------------------------------------------------ helpers
    def _classify_var(
        self,
        var: FrameVar,
        step: StepFrame,
        out: ClassifiedFrame,
        pending_arrays: list[tuple[tuple[int, str, str], str, int]],
        pending_structs: list[tuple[str, str]],
    ) -> None:
        ins = self.ins
        caps = ins.settings
        leaf = var.frame_level == 0
        vtype = var.type.strip()
        name = display_name(var.name)

        if points_at_array(vtype):
            if leaf:
                out.locals[var.name] = _pointer_local(var.value)
            return
        if "[" in vtype:
            matrix = FIXED_2D_ARRAY_RE.match(vtype)
            if matrix:
                elem_type = matrix.group(1).strip()
                rows, cols = int(matrix.group(2)), int(matrix.group(3))
                key = (step.ctx.depth - var.frame_level, var.owner_func, name)
                expr = name
                if leaf:
                    # The frame can only become a caller from a line that calls user
                    # code, so the base is captured there. Length 0: a matrix is no
                    # length proof for 1D buffers.
                    if ins.source.has_user_call(step.ctx.line):
                        pending_arrays.append((key, f"&{name}[0][0]", 0))
                else:
                    base = ins.stack_addresses.get(key)
                    if not base:
                        return
                    expr = f"*({elem_type} (*)[{rows}][{cols}])({base})"
                out.matrices.append(
                    FixedMatrixVar(
                        name,
                        elem_type,
                        min(rows, caps.max_matrix_dim),
                        min(cols, caps.max_matrix_dim),
                        var.frame_level,
                        expr,
                    )
                )
                return
            array = FIXED_ARRAY_RE.match(vtype)
            if array:
                elem_type = array.group(1).strip()
                length = min(int(array.group(2)), caps.max_array_elements)
                key = (step.ctx.depth - var.frame_level, var.owner_func, name)
                if leaf:
                    pending_arrays.append((key, f"&{name}[0]", length))
                    out.arrays.append(FixedArrayVar(name, elem_type, length, 0, name))
                else:
                    base = ins.stack_addresses.get(key)
                    if base:
                        expr = f"*({elem_type}[{length}]*)({base})"
                        out.arrays.append(
                            FixedArrayVar(name, elem_type, length, var.frame_level, expr)
                        )
            return

        info = ins.types.resolve(vtype)
        raw = var.value
        if info.is_pointer:
            addr = None if is_null_or_invalid_address(raw) else extract_hex_address(raw)
            if leaf:
                out.locals[var.name] = addr or NULL_LOCAL
            if addr is None:
                return
            pointer = PointerVar(name, info.target, addr, var.frame_level, var.owner_func)
            if info.kind is TypeKind.STRUCT_PTR_ARRAY:
                if ins.is_live_struct_address(addr):
                    out.struct_tables.append(pointer)
            elif info.kind is TypeKind.PRIMITIVE_PTR_ARRAY:
                if ins.is_live_struct_address(addr):
                    out.pointer_matrices.append(pointer)
            elif info.kind is TypeKind.STRUCT_PTR:
                if not is_valid_heap_or_data_address(addr):
                    return
                out.struct_roots[var.name] = (addr, info.target)
                out.root_levels.setdefault(name, var.frame_level)
                ins.heap.ensure(addr, info.target, step.step)
            elif is_valid_memory_buffer_address(addr):
                body = ins.source.function_body(var.owner_func, step.ctx.line if leaf else 0)
                if not is_scalar_reference_pointer(body, name):
                    out.buffers.append(pointer)
            return

        if info.kind is TypeKind.STRUCT_VAL:
            if leaf:
                pending_structs.append((var.name, info.target))
            return

        if raw is None:
            return
        parsed = parse_scalar(raw)
        if isinstance(parsed, int) and not isinstance(parsed, bool):
            out.scalars.setdefault(var.name, parsed)
            if leaf:
                out.leaf_scalars[var.name] = parsed
                out.locals[var.name] = format_scalar_val(parsed)
        elif leaf:
            out.locals[var.name] = parsed
