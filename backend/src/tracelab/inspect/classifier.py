"""Pass 1: sort the scope-filtered frame variables by the shape of their type.

Every pointer is null-guarded before anything else happens to it, so a
``0x0`` such as ``AVLNode *T2 = x->right;`` only ever becomes the local ``"0x0"``
and never a dereference expression. Stack addresses needed later (fixed arrays
for buffer-length proofs, stack-allocated structs as graph roots) are resolved in
a single batched round trip.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from tracelab.analysis.pointer_usage import is_scalar_reference_pointer
from tracelab.contracts.snapshot import Scalar
from tracelab.dwarf.ptype_parser import FIXED_2D_ARRAY_RE, FIXED_ARRAY_RE
from tracelab.dwarf.type_resolver import TypeKind
from tracelab.gdb.errors import TraceAbort
from tracelab.gdb.frames import FrameSnapshot, FrameVar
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


def display_name(var_name: str) -> str:
    """``fact#1:node`` -> ``node`` (shadowed caller pointers keep a qualified key)."""
    return var_name.rsplit(":", maxsplit=1)[-1]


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
    cols: int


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
                    self.ins.bounds.remember(base, length)
            for name, struct_type in pending_structs:
                addr = extract_hex_address(results.get(f"&{name}"))
                if addr and is_valid_heap_or_data_address(addr):
                    out.struct_roots[name] = (addr, struct_type)
                    out.locals[name] = addr
        return out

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

        if "[" in vtype:
            matrix = FIXED_2D_ARRAY_RE.match(vtype)
            if matrix:
                if leaf:
                    out.matrices.append(
                        FixedMatrixVar(
                            name,
                            matrix.group(1).strip(),
                            min(int(matrix.group(2)), caps.max_matrix_dim),
                            min(int(matrix.group(3)), caps.max_matrix_dim),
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
                ins.heap.revive_if_reallocated(
                    addr, name, info.target, step.step, step.prev_line_text
                )
                out.struct_roots[var.name] = (addr, info.target)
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
