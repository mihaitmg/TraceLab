"""Element readers shared by the array passes and the pointer crawler.

* ``serialize_compound`` turns one struct value into a compound array element.
* ``parse_address_slots`` reads a table of pointers as live addresses.
* ``pointer_slice_expr`` / ``typed_slice_expr`` build the batched slice reads.
* ``StructArrayReader`` reads a buffer of structs (or of struct pointers).
* ``frame_view`` is the frame context an array's cursors resolve in.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from tracelab.analysis.context import IntEvaluator, StopContext, bind_to_scalars
from tracelab.contracts.snapshot import ArrayElement, ArraySnapshot, CompoundElement, Scalar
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
from tracelab.inspect.classifier import ClassifiedFrame
from tracelab.inspect.context import Inspectors, StepFrame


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
