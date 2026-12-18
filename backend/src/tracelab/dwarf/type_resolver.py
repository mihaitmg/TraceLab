"""Classify C types reported by GDB into the shapes the inspector understands.

Every decision comes from the type spelling and from ``ptype`` (DWARF) output:
struct tags, typedef names and field names are never special-cased. Results are
cached per spelling for the whole session, so each distinct type costs at most
one ``ptype`` round trip.

:meth:`TypeResolver.pointer_nesting` also tells how deep inside a value a pointer
may hide, so evidence decoded field by field knows what it cannot see, and
:meth:`TypeResolver.points_at_pointers` whether a value may lead to memory holding
pointers. Both resolve typedefs, and both treat a type nobody could resolve as one
that may hide a pointer anywhere: unknown never reads as "holds no pointer".
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from enum import StrEnum

from tracelab.analysis.c_lexicon import PRIMITIVE_TYPES, is_system_or_runtime_symbol
from tracelab.dwarf.array_types import declarator_nesting
from tracelab.dwarf.ptype_parser import (
    POINTER_TYPE_RE,
    array_base_type,
    array_element_type,
    parse_ptype_fields,
    parse_ptype_offsets,
    ptype_struct_header,
    ptype_tail,
    strip_qualifiers,
    untagged_aggregate,
)
from tracelab.gdb.errors import TraceAbort
from tracelab.heap.address_space import extract_hex_address

logger = logging.getLogger(__name__)

PtypeQuery = Callable[[str], str]
"""Runs ``ptype <type>`` and returns its console text (``""`` on failure)."""

_FUNCTION_POINTER_RE = re.compile(r"^[^()\[{]*(?:\(\s*\*+\s*)*\(\s*\*\s*\)\s*\(")
"""``R (*)(P)``: the innermost declarator is one ``*`` applied to a parameter list. Neither
``T (*)[4]`` (data) nor ``R (**)(P)`` (a table of function pointers) is one."""

_SIGNATURE_RE = re.compile(r"\)\s*\(")
_ARRAY_TAIL_RE = re.compile(r"^\**\s*\[")
_POINTER_TO_ARRAY_RE = re.compile(r"\(\s*\*\s*\)\s*\[")

MAX_TYPEDEF_DEPTH = 8
FOLDED_AGGREGATE_NESTING = 2
"""Nesting assumed for ``struct {...}`` / ``union {...}`` members whose fields ptype folded."""
UNKNOWN_NESTING = FOLDED_AGGREGATE_NESTING
"""Nesting of a type ``ptype`` could not resolve (failed query, unknown typedef or union,
struct without a layout): a pointer may hide anywhere inside it."""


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


_STRUCT_TAIL_KINDS = {
    "": TypeKind.STRUCT_VAL,
    "*": TypeKind.STRUCT_PTR,
    "**": TypeKind.STRUCT_PTR_ARRAY,
}
"""What a typedef whose ``ptype`` shows a struct body is, by the text after the body. Any
other tail (``[4]``, ``*(*)(int)``, ``***``) names an array, code or a deeper pointer."""


class TypeResolver:
    def __init__(self, ptype: PtypeQuery) -> None:
        self._ptype = ptype
        self._types: dict[str, TypeInfo] = {}
        self._structs: dict[str, StructLayout] = {}
        self._ptype_cache: dict[str, str] = {}
        self._field_shapes: dict[str, tuple[FieldShape | None, str]] = {}
        self._nesting: dict[str, int | None] = {}
        self._aims: dict[str, bool] = {}

    # ------------------------------------------------------------------ public
    def resolve(self, raw_type: str) -> TypeInfo:
        return self._resolve(strip_qualifiers(raw_type), 0)

    def struct_fields(self, struct_type: str) -> dict[str, str]:
        """Ordered ``{field: declared type}`` of a struct (empty when unknown)."""
        return self._layout(strip_qualifiers(struct_type)).fields

    def struct_offsets(self, struct_type: str) -> tuple[list[int | None], int] | None:
        """``(member offsets, size)`` of a struct (``None`` when GDB shows no layout)."""
        return parse_ptype_offsets(self._query(f"/o {strip_qualifiers(struct_type)}"))

    def struct_name(self, struct_type: str) -> str:
        """The canonical name of a struct type (``Node`` -> ``struct Node``)."""
        return self._layout(strip_qualifiers(struct_type)).name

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
                spelled = self.spelled_array(decl)
                element = array_element_type(spelled) or spelled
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

    def pointer_nesting(self, decl: str) -> int | None:
        """How deep inside a value of type ``decl`` a pointer may sit.

        ``None``: the type resolved and cannot hold a pointer; ``0``: it is one (data
        or function pointer, typedefs included); ``1``: a direct member or array
        element is one; ``>= 2``: one sits behind a nested struct value member, or
        anywhere inside a union. An aggregate reports its deepest pointer; an array of
        aggregates reports its element's nesting. A type that cannot be resolved
        reports :data:`UNKNOWN_NESTING`. Memoised per spelling.
        """
        clean = strip_qualifiers(decl)
        if clean in self._nesting:
            return self._nesting[clean]
        self._nesting[clean] = None  # guards a malformed self-containing type
        nesting = self._nesting_of(clean)
        self._nesting[clean] = nesting
        return nesting

    def points_at_pointers(self, decl: str) -> bool:
        """A value of type ``decl`` may point at memory that holds pointers.

        True for ``T **``, ``void *``, a pointer to a struct or union that holds
        pointers or whose layout is unknown, typedefs of any of these
        (``typedef void *Handle;``), and any spelling that cannot be resolved, since it
        may be any of them. False for function pointers, pointers to pointer-free data
        (``char *``, ``struct Item *``), plain scalars and their typedefs, and array
        values. Memoised per spelling, on top of the memoised ``ptype`` queries.
        """
        aims = self._aims.get(decl)
        if aims is None:
            aims = self._aims_at_pointers(strip_qualifiers(decl))
            self._aims[decl] = aims
        return aims

    def is_function_pointer(self, decl: str) -> bool:
        """``decl`` is a pointer to a function, spelled out or named by a typedef
        (``typedef int (*Compare)(const void *, const void *);``)."""
        clean = strip_qualifiers(decl)
        if "(" in clean or "[" in clean:
            return _FUNCTION_POINTER_RE.match(clean) is not None
        if not clean or clean.startswith(("struct ", "union ", "enum ", "void ")):
            return False
        if self.resolve(clean).kind is not TypeKind.OTHER:
            return False
        return self.names_function_pointer(clean)

    def names_function_pointer(self, name: str) -> bool:
        """A typedef, or a variable in scope, whose type is a pointer to a function.

        GDB answers from DWARF, typedefs resolved: nothing is read from the program.
        """
        target = strip_qualifiers(self._query(name).removeprefix("type =").strip())
        _, declarator = untagged_aggregate(target) or ("", target)
        return _FUNCTION_POINTER_RE.match(declarator) is not None

    def spelled_array(self, decl: str) -> str:
        """A typedef of an array of structs or of struct pointers, spelled out:
        ``struct Node *[4]`` for ``typedef struct Node *Table[4];``. Any other ``decl``
        is returned as it is."""
        clean = strip_qualifiers(decl)
        if not clean.isidentifier() or clean in PRIMITIVE_TYPES:
            return decl
        dump = self._query(clean)
        tail = strip_qualifiers(ptype_tail(dump))
        if "type = struct" not in dump or not _ARRAY_TAIL_RE.match(tail):
            return decl
        body = strip_qualifiers(dump.removeprefix("type =").strip())
        element = ptype_struct_header(dump) or body[: body.rindex("}") + 1]
        return f"{element} {tail}"

    def pointee_aggregate(self, decl: str, levels: int) -> str | None:
        """The struct or union exactly ``levels`` spelled ``*`` behind ``decl``.

        ``struct Node *`` (1) and ``struct Node **`` (2) give ``struct Node``;
        ``union U *`` gives ``union U``, the name the in-GDB crawl looks a union up by
        (typedefs of either kept as spelled). ``None`` when anything else sits there:
        ``void``, an enum, a scalar, a deeper pointer (``struct Node ***`` at 2), code,
        an untagged aggregate, or a type nobody can resolve.
        """
        clean = strip_qualifiers(decl)
        for _ in range(levels):
            if not clean.endswith("*"):
                return None
            clean = clean[:-1].strip()
        if not clean or any(mark in clean for mark in "*([{"):
            return None
        info = self.resolve(clean)
        if info.kind is TypeKind.STRUCT_VAL:
            return info.target
        if info.kind is not TypeKind.OTHER or is_system_or_runtime_symbol(clean, clean):
            return None  # glibc's unions (``pthread_mutex_t``) are runtime state, not cards
        dump = self._query(clean)
        body = strip_qualifiers(dump.removeprefix("type =").strip())
        if body.startswith("union") and "{" in dump and not ptype_tail(dump):
            return clean
        return None

    # ------------------------------------------------------------------ internals
    def _aims_at_pointers(self, clean: str) -> bool:
        body, declarator = untagged_aggregate(clean) or ("", clean)
        if body and declarator == "*":
            return self.pointer_nesting(body) is not None
        if "(" in declarator:
            if _SIGNATURE_RE.search(declarator):  # code, or a table of code addresses
                return False
            base = body or declarator[: declarator.index("(")]
            return not _POINTER_TO_ARRAY_RE.search(declarator) or (
                self.pointer_nesting(base) is not None
            )
        if "[" in declarator:
            return False
        if clean.endswith("*"):
            target = clean[:-1].strip()
            return target == "void" or self.pointer_nesting(target) is not None
        nesting = self.pointer_nesting(clean)
        if nesting is None:  # resolved, and no pointer inside
            return False
        if nesting > 0:  # an aggregate, or a type nobody could resolve
            return True
        info = self.resolve(clean)  # a pointer typedef: judge what it points at
        if info.kind is TypeKind.PRIMITIVE_PTR:
            return False
        if info.kind is TypeKind.STRUCT_PTR:
            return self.pointer_nesting(info.target) is not None
        return True  # pointer tables, ``void *`` and other pointers left "other"

    def _nesting_of(self, clean: str) -> int | None:
        if not clean:
            return UNKNOWN_NESTING
        _, declarator = untagged_aggregate(clean) or ("", clean)
        if (nested := declarator_nesting(declarator)) is not None:
            return nested
        base = array_base_type(clean)
        if base != clean:
            element = self.pointer_nesting(base)
            return None if element is None else max(element, 1)
        untagged = untagged_aggregate(clean)
        if untagged is not None:
            return self._untagged_nesting(*untagged)
        if "*" in clean:
            return 0
        if clean.split(None, 1)[0] == "enum" or clean in PRIMITIVE_TYPES:
            return None
        info = self.resolve(clean)
        if info.is_pointer:
            return 0
        if info.kind is TypeKind.PRIMITIVE:
            return None
        if info.kind is TypeKind.STRUCT_VAL:
            fields = self.struct_fields(info.target)
            if not fields:  # no layout (an incomplete or unknown struct): it may hold anything
                return UNKNOWN_NESTING
            return self._members_nesting(fields.values(), union=False)
        return self._dump_nesting(clean)

    def _untagged_nesting(self, body: str, declarator: str) -> int | None:
        if "*" in declarator:
            return 0
        keyword = body.split(None, 1)[0]
        if keyword == "enum":
            return None
        fields = parse_ptype_fields(body)
        if not fields:  # ``{...}``: ptype folded the members away
            return FOLDED_AGGREGATE_NESTING
        return self._members_nesting(fields.values(), union=keyword == "union")

    def _dump_nesting(self, clean: str) -> int | None:
        """A union, enum or typedef the shape table leaves as "other": read its ``ptype``."""
        dump = self._query(clean)
        body = dump.removeprefix("type =").strip()
        if not dump.startswith("type =") or not body:
            return UNKNOWN_NESTING  # ptype failed: nothing is known about the type
        if "{" not in body:
            # ``ptype`` echoing the spelling names a base type (``void``, ``long double``).
            return None if body == clean else self.pointer_nesting(body)
        tail = ptype_tail(dump)
        if (nested := declarator_nesting(tail)) is not None:
            return nested
        if tail.startswith("*"):
            return 1 if "[" in tail else 0
        keyword = body.split(None, 1)[0]
        if keyword == "enum":
            return None
        fields = parse_ptype_fields(dump)
        if not fields:  # an incomplete union or struct: its members are unknown
            return UNKNOWN_NESTING
        return self._members_nesting(fields.values(), union=keyword == "union")

    def _members_nesting(self, decls: Iterable[str], *, union: bool) -> int | None:
        deepest: int | None = None
        for decl in decls:
            inner = self.pointer_nesting(array_base_type(decl))
            if inner is not None:
                deepest = inner + 1 if deepest is None else max(deepest, inner + 1)
        if deepest is None or not union:
            return deepest
        return max(deepest, 2)

    def _declared_shape(self, clean: str) -> tuple[FieldShape | None, str]:
        """``(shape, clean)``; the shape is ``None`` when the type alone settles nothing."""
        if not clean:
            return None, clean
        untagged = untagged_aggregate(clean)
        if untagged is not None:
            pointer = "*" in untagged[1]
            return (FieldShape(True, TypeKind.OTHER, "") if pointer else None), clean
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
            except TraceAbort:
                raise
            except Exception:  # a failed ptype only degrades this type to "other"
                logger.debug("ptype %s failed", type_name, exc_info=True)
                cached = ""
            self._ptype_cache[type_name] = cached
        return cached

    def _layout(self, struct_type: str) -> StructLayout:
        layout = self._structs.get(struct_type)
        if layout is None:
            dump = self._query(struct_type)
            if ptype_tail(dump):  # a pointer, array or function typedef: no members of its own
                dump = ""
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
        if "{" in clean:  # spelled by its members: GDB has no name to look up
            return self._remember(clean, TypeInfo(TypeKind.OTHER, clean))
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
            if "(" in clean or "[" in clean:  # ``struct Node *(*)(int)``, ``struct Node [4]``
                return self._remember(clean, TypeInfo(TypeKind.OTHER, clean))
            layout = self._layout(clean)
            if not layout.fields and is_system_or_runtime_symbol(layout.name, layout.name):
                return self._remember(clean, TypeInfo(TypeKind.OTHER, clean))
            return self._remember(clean, TypeInfo(TypeKind.STRUCT_VAL, layout.name))

        # A typedef name (or something unusual): let ptype unwrap one level.
        dump = self._query(clean)
        if "type = struct" in dump:
            kind = _STRUCT_TAIL_KINDS.get(strip_qualifiers(ptype_tail(dump)))
            if kind is None:
                return self._remember(clean, TypeInfo(TypeKind.OTHER, clean))
            header = ptype_struct_header(dump)
            canonical = header or clean
            if is_system_or_runtime_symbol(canonical, canonical):
                return self._remember(clean, TypeInfo(TypeKind.OTHER, clean))
            known = self._structs.get(canonical)
            if known is None:
                known = StructLayout(canonical, f"{canonical} *", parse_ptype_fields(dump))
                self._structs[canonical] = known
            self._structs.setdefault(clean, known)
            return self._remember(clean, TypeInfo(kind, canonical))
        if dump.startswith("type ="):
            unwrapped = strip_qualifiers(dump.removeprefix("type =").strip())
            if unwrapped and unwrapped != clean and "{" not in unwrapped:
                return self._remember(clean, self._resolve(unwrapped, depth + 1))
        return self._remember(clean, TypeInfo(TypeKind.OTHER, clean))


__all__ = [
    "POINTER_KINDS",
    "UNKNOWN_NESTING",
    "FieldShape",
    "StructLayout",
    "TypeInfo",
    "TypeKind",
    "TypeResolver",
]
