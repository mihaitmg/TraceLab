"""The alignment a live pointer must have, read from the DWARF type it points at.

The answer is a lower bound: a type whose alignment is not known reads as 1, so "this
address is misaligned" is only ever said of a type that proves it.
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
        members = types.struct_fields(info.target).values()
        return max((_value_alignment(types, m, depth + 1) for m in members), default=1)
    return 1
