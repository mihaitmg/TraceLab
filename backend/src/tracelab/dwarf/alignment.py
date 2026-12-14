"""The alignment a live pointer must have, read from the DWARF type it points at.

The answer is a lower bound: a type whose alignment is not known reads as 1, so "this
address is misaligned" is only ever said of a type that proves it. DWARF does not mark a
packed struct, and GDB's ``_Alignof`` ignores the attribute, so a struct is aligned like its
widest member only when its offsets and its size agree.

It is what C asks of a pointer, not what the hardware does: a pointer to a packed struct's
``int`` member is misaligned for ``int``, and reads as such.
"""

from __future__ import annotations

from tracelab.dwarf.ptype_parser import array_base_type, strip_qualifiers
from tracelab.dwarf.type_resolver import TypeKind, TypeResolver

POINTER_ALIGNMENT = 8
MAX_STRUCT_DEPTH = 8

_PRIMITIVE_ALIGNMENTS = {
    "short": 2,
    "unsigned short": 2,
    "int": 4,
    "unsigned int": 4,
    "float": 4,
    "long": 8,
    "unsigned long": 8,
    "long long": 8,
    "unsigned long long": 8,
    "double": 8,
}
"""Base types as GDB names them, on the 64-bit ABIs (x86-64 and arm64 agree)."""


def pointee_alignment(types: TypeResolver, decl: str) -> int:
    """Alignment of what a pointer of type ``decl`` points at (typedefs resolved)."""
    clean = strip_qualifiers(decl)
    if clean.endswith("**"):
        return POINTER_ALIGNMENT
    info = types.resolve(clean)
    if info.kind in {TypeKind.PRIMITIVE_PTR_ARRAY, TypeKind.STRUCT_PTR_ARRAY}:
        return POINTER_ALIGNMENT
    if info.kind in {TypeKind.PRIMITIVE_PTR, TypeKind.STRUCT_PTR}:
        return _value_alignment(types, info.target, 0)
    return 1


def _value_alignment(types: TypeResolver, decl: str, depth: int) -> int:
    if depth > MAX_STRUCT_DEPTH:  # a malformed type that contains itself
        return 1
    if "{" in decl:
        return 1
    element = array_base_type(decl)
    if types.pointer_nesting(element) == 0:  # a data or function pointer, typedefs included
        return POINTER_ALIGNMENT
    info = types.resolve(element)
    if info.kind is TypeKind.PRIMITIVE:
        return _PRIMITIVE_ALIGNMENTS.get(info.target, 1)
    if info.kind is TypeKind.STRUCT_VAL:
        return _struct_alignment(types, info.target, depth)
    return 1


def _struct_alignment(types: TypeResolver, struct: str, depth: int) -> int:
    members = types.struct_fields(struct).values()
    alignments = [_value_alignment(types, member, depth + 1) for member in members]
    if max(alignments, default=1) == 1:
        return 1
    layout = types.struct_offsets(struct)
    if layout is None or len(layout[0]) != len(alignments):
        return 1
    offsets, size = layout
    placed = [(o, a) for o, a in zip(offsets, alignments, strict=True) if o is not None]
    widest = max((a for _, a in placed), default=1)
    natural = size % widest == 0 and all(o % a == 0 for o, a in placed)
    return widest if natural else 1
