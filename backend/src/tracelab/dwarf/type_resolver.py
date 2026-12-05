"""Classify C types reported by GDB into the shapes the inspector understands.

Every decision comes from the type spelling and from ``ptype`` (DWARF) output:
struct tags, typedef names and field names are never special-cased. Results are
cached per spelling for the whole session, so each distinct type costs at most
one ``ptype`` round trip.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum

from tracelab.analysis.c_lexicon import PRIMITIVE_TYPES, is_system_or_runtime_symbol
from tracelab.dwarf.ptype_parser import (
    POINTER_TYPE_RE,
    array_element_type,
    parse_ptype_fields,
    ptype_struct_header,
    ptype_tail,
    strip_qualifiers,
)
from tracelab.heap.address_space import extract_hex_address

PtypeQuery = Callable[[str], str]
"""Runs ``ptype <type>`` and returns its console text (``""`` on failure)."""

MAX_TYPEDEF_DEPTH = 8


class TypeKind(StrEnum):
    PRIMITIVE = "primitive"
    PRIMITIVE_PTR = "primitive_ptr"
    """``T *`` over a primitive: a buffer or a scalar out-parameter."""
    PRIMITIVE_PTR_ARRAY = "primitive_ptr_array"
    """``T **`` over a primitive: a row-pointer matrix."""
    STRUCT_VAL = "struct_val"
    STRUCT_PTR = "struct_ptr"
    STRUCT_PTR_ARRAY = "struct_ptr_array"
    """``S **``: a table of struct pointers (vertex table, bucket array)."""
    OTHER = "other"


POINTER_KINDS = frozenset(
    {
        TypeKind.PRIMITIVE_PTR,
        TypeKind.PRIMITIVE_PTR_ARRAY,
        TypeKind.STRUCT_PTR,
        TypeKind.STRUCT_PTR_ARRAY,
    }
)


@dataclass(frozen=True, slots=True)
class TypeInfo:
    kind: TypeKind
    target: str
    """Primitive base type, or the canonical struct spelling (``struct Node`` / typedef)."""

    @property
    def is_pointer(self) -> bool:
        return self.kind in POINTER_KINDS


@dataclass(slots=True)
class StructLayout:
    name: str
    deref_cast: str
    """Pointer type used to dereference an address: ``struct Node *``."""
    fields: dict[str, str] = field(default_factory=dict)
    has_struct_links: bool | None = None


@dataclass(frozen=True, slots=True)
class FieldShape:
    is_pointer: bool
    kind: TypeKind
    target: str


_VALUE_POINTER = FieldShape(True, TypeKind.OTHER, "")
"""A field whose type settles nothing but whose value reads as an address."""


class TypeResolver:
    def __init__(self, ptype: PtypeQuery) -> None:
        self._ptype = ptype
        self._types: dict[str, TypeInfo] = {}
        self._structs: dict[str, StructLayout] = {}
        self._ptype_cache: dict[str, str] = {}
        self._field_shapes: dict[str, tuple[FieldShape | None, str]] = {}

    # ------------------------------------------------------------------ public
    def resolve(self, raw_type: str) -> TypeInfo:
        return self._resolve(strip_qualifiers(raw_type), 0)

    def struct_fields(self, struct_type: str) -> dict[str, str]:
        """Ordered ``{field: declared type}`` of a struct (empty when unknown)."""
        return self._layout(strip_qualifiers(struct_type)).fields

    def deref_expr(self, struct_type: str, address: str) -> str:
        """``*((struct Node *)0x4052a0)`` using the canonical pointer cast."""
        layout = self._layout(strip_qualifiers(struct_type))
        return f"*(({layout.deref_cast}){address})"

    def has_struct_links(self, struct_type: str) -> bool:
        """True when the struct holds a pointer (or pointer array) to any struct."""
        layout = self._layout(strip_qualifiers(struct_type))
        if layout.has_struct_links is None:
            layout.has_struct_links = False  # guards recursive self-reference
            for decl in layout.fields.values():
                element = array_element_type(decl) or decl
                if self.resolve(element).kind in {TypeKind.STRUCT_PTR, TypeKind.STRUCT_PTR_ARRAY}:
                    layout.has_struct_links = True
                    break
        return layout.has_struct_links

    def field_shape(self, declared_type: str, raw_value: str) -> FieldShape:
        """Pointer-ness of a struct field from its DWARF type, else from its value.

        The crawler asks this for every field of every node at every step. The part
        decided by the declared type is memoised per spelling (type resolution never
        changes within a session); the value fallback is evaluated on every call.
        """
        declared = self._field_shapes.get(declared_type)
        if declared is None:
            declared = self._declared_shape(strip_qualifiers(declared_type))
            self._field_shapes[declared_type] = declared
        shape, clean = declared
        if shape is not None:
            return shape
        if extract_hex_address(raw_value) or raw_value.strip().lower().startswith("0x"):
            return _VALUE_POINTER
        return FieldShape(False, TypeKind.PRIMITIVE, clean or "int")

    def struct_target(self, spelling: str, fallback: str) -> str:
        """Canonical struct name for an element/target type spelled in a declaration."""
        clean = strip_qualifiers(spelling).rstrip("*").strip() or fallback
        if clean.startswith("struct "):
            return clean
        info = self.resolve(clean)
        if info.kind in {TypeKind.STRUCT_VAL, TypeKind.STRUCT_PTR, TypeKind.STRUCT_PTR_ARRAY}:
            return info.target
        return clean

    # ------------------------------------------------------------------ internals
    def _declared_shape(self, clean: str) -> tuple[FieldShape | None, str]:
        """``(shape, clean)``; the shape is ``None`` when the type alone settles nothing."""
        if not clean:
            return None, clean
        if clean in PRIMITIVE_TYPES:
            return FieldShape(False, TypeKind.PRIMITIVE, clean), clean
        info = self.resolve(clean)
        if info.is_pointer or "*" in clean:
            return FieldShape(True, info.kind, info.target), clean
        if info.kind in {TypeKind.PRIMITIVE, TypeKind.STRUCT_VAL}:
            return FieldShape(False, info.kind, info.target), clean
        return None, clean

    def _query(self, type_name: str) -> str:
        cached = self._ptype_cache.get(type_name)
        if cached is None:
            try:
                cached = self._ptype(type_name).strip()
            except Exception:  # a failed ptype only degrades this type to "other"
                cached = ""
            self._ptype_cache[type_name] = cached
        return cached

    def _layout(self, struct_type: str) -> StructLayout:
        layout = self._structs.get(struct_type)
        if layout is None:
            dump = self._query(struct_type)
            header = ptype_struct_header(dump)
            canonical = header or struct_type
            layout = self._structs.get(canonical)
            if layout is None:
                layout = StructLayout(
                    name=canonical,
                    deref_cast=f"{canonical} *",
                    fields=parse_ptype_fields(dump),
                )
                self._structs[canonical] = layout
            self._structs[struct_type] = layout
        return layout

    def _remember(self, key: str, info: TypeInfo) -> TypeInfo:
        self._types[key] = info
        return info

    def _resolve(self, clean: str, depth: int) -> TypeInfo:
        cached = self._types.get(clean)
        if cached is not None:
            return cached
        if not clean or depth > MAX_TYPEDEF_DEPTH or is_system_or_runtime_symbol(clean, clean):
            return self._remember(clean, TypeInfo(TypeKind.OTHER, clean))
        if clean in PRIMITIVE_TYPES:
            return self._remember(clean, TypeInfo(TypeKind.PRIMITIVE, clean))

        pointer = POINTER_TYPE_RE.match(clean)
        if pointer:
            base = pointer.group(1).strip()
            base_info = self._resolve(base, depth + 1)
            promoted = {
                TypeKind.PRIMITIVE: TypeKind.PRIMITIVE_PTR,
                TypeKind.PRIMITIVE_PTR: TypeKind.PRIMITIVE_PTR_ARRAY,
                TypeKind.STRUCT_VAL: TypeKind.STRUCT_PTR,
                TypeKind.STRUCT_PTR: TypeKind.STRUCT_PTR_ARRAY,
            }.get(base_info.kind)
            if promoted is None:
                return self._remember(clean, TypeInfo(TypeKind.OTHER, clean))
            return self._remember(clean, TypeInfo(promoted, base_info.target))

        if clean.startswith("struct "):
            layout = self._layout(clean)
            if not layout.fields and is_system_or_runtime_symbol(layout.name, layout.name):
                return self._remember(clean, TypeInfo(TypeKind.OTHER, clean))
            return self._remember(clean, TypeInfo(TypeKind.STRUCT_VAL, layout.name))

        # A typedef name (or something unusual): let ptype unwrap one level.
        dump = self._query(clean)
        if "type = struct" in dump:
            header = ptype_struct_header(dump)
            canonical = header or clean
            if is_system_or_runtime_symbol(canonical, canonical):
                return self._remember(clean, TypeInfo(TypeKind.OTHER, clean))
            known = self._structs.get(canonical)
            if known is None:
                known = StructLayout(canonical, f"{canonical} *", parse_ptype_fields(dump))
                self._structs[canonical] = known
            self._structs.setdefault(clean, known)
            tail = ptype_tail(dump)
            if tail.startswith("**"):
                kind = TypeKind.STRUCT_PTR_ARRAY
            elif tail.startswith("*"):
                kind = TypeKind.STRUCT_PTR
            else:
                kind = TypeKind.STRUCT_VAL
            return self._remember(clean, TypeInfo(kind, canonical))
        if dump.startswith("type ="):
            unwrapped = strip_qualifiers(dump.removeprefix("type =").strip())
            if unwrapped and unwrapped != clean and "{" not in unwrapped:
                return self._remember(clean, self._resolve(unwrapped, depth + 1))
        return self._remember(clean, TypeInfo(TypeKind.OTHER, clean))


__all__ = ["POINTER_KINDS", "FieldShape", "StructLayout", "TypeInfo", "TypeKind", "TypeResolver"]
