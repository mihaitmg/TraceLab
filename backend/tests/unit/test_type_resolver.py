from __future__ import annotations

import pytest

from tracelab.dwarf.ptype_parser import parse_ptype_fields, ptype_tail, strip_qualifiers
from tracelab.dwarf.type_resolver import TypeKind, TypeResolver

PTYPES = {
    "struct Item": "type = struct Item {\n    int id;\n    double score;\n}",
    "struct Vertex": (
        "type = struct Vertex {\n    int label;\n    struct Vertex *next;\n"
        "    struct Vertex *adj[4];\n    char tag[8];\n}"
    ),
    "Vertex": (
        "type = struct Vertex {\n    int label;\n    struct Vertex *next;\n"
        "    struct Vertex *adj[4];\n    char tag[8];\n}"
    ),
    "VertexRef": "type = struct Vertex {\n    int label;\n} *",
    "Point": "type = struct {\n    int x;\n    int y;\n}",
    "Count": "type = unsigned long",
    "Color": "type = enum Color {RED, GREEN}",
    "struct Link": "type = struct Link {\n    int tag;\n    struct Link *next;\n}",
    "struct Pair": "type = struct Pair {\n    int a;\n    char *s;\n}",
    "struct Holder": "type = struct Holder {\n    int n;\n    struct Pair p;\n}",
    "struct Mixed": ("type = struct Mixed {\n    struct Mixed *next;\n    struct Pair p;\n}"),
    "union U": "type = union U {\n    long l;\n    char *s;\n}",
    "union Num": "type = union Num {\n    long l;\n    double d;\n}",
    "Callback": "type = void (*)(int)",
}


class FakePtype:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def __call__(self, type_name: str) -> str:
        self.calls.append(type_name)
        return PTYPES.get(type_name, "")


@pytest.fixture
def ptype() -> FakePtype:
    return FakePtype()


@pytest.fixture
def resolver(ptype: FakePtype) -> TypeResolver:
    return TypeResolver(ptype)


def test_parse_ptype_fields_keeps_order_and_array_suffix() -> None:
    fields = parse_ptype_fields(PTYPES["struct Vertex"])
    assert list(fields) == ["label", "next", "adj", "tag"]
    assert fields["adj"] == "struct Vertex *[4]"
    assert fields["tag"] == "char[8]"


def test_parse_ptype_fields_skips_nested_anonymous_members() -> None:
    dump = (
        "type = struct Box {\n    int w;\n    union {\n"
        "        int a;\n        float b;\n    } u;\n}"
    )
    assert parse_ptype_fields(dump) == {"w": "int", "u": "union {...}"}


def test_strip_qualifiers_and_tail() -> None:
    assert strip_qualifiers("const char *") == "char *"
    assert strip_qualifiers("struct constraint *") == "struct constraint *"
    assert strip_qualifiers("char * const *") == "char **"
    assert ptype_tail(PTYPES["VertexRef"]) == "*"


@pytest.mark.parametrize(
    ("spelling", "kind", "target"),
    [
        ("int", TypeKind.PRIMITIVE, "int"),
        ("const int *", TypeKind.PRIMITIVE_PTR, "int"),
        ("int **", TypeKind.PRIMITIVE_PTR_ARRAY, "int"),
        ("struct Item", TypeKind.STRUCT_VAL, "struct Item"),
        ("struct Item *", TypeKind.STRUCT_PTR, "struct Item"),
        ("struct Item **", TypeKind.STRUCT_PTR_ARRAY, "struct Item"),
        ("Vertex *", TypeKind.STRUCT_PTR, "struct Vertex"),
        ("Vertex **", TypeKind.STRUCT_PTR_ARRAY, "struct Vertex"),
        ("VertexRef", TypeKind.STRUCT_PTR, "struct Vertex"),
        ("Point", TypeKind.STRUCT_VAL, "Point"),
        ("Count", TypeKind.PRIMITIVE, "unsigned long"),
        ("Count *", TypeKind.PRIMITIVE_PTR, "unsigned long"),
        ("Color", TypeKind.OTHER, "Color"),
        ("struct _IO_FILE *", TypeKind.OTHER, "struct _IO_FILE *"),
    ],
)
def test_resolve_shapes(resolver: TypeResolver, spelling: str, kind: TypeKind, target: str) -> None:
    info = resolver.resolve(spelling)
    assert info.kind == kind
    assert info.target == target


def test_resolution_is_cached(resolver: TypeResolver, ptype: FakePtype) -> None:
    resolver.resolve("Vertex *")
    resolver.resolve("Vertex *")
    resolver.resolve("Vertex **")
    assert ptype.calls.count("Vertex") == 1


def test_struct_links_and_deref(resolver: TypeResolver) -> None:
    assert resolver.has_struct_links("struct Vertex")
    assert not resolver.has_struct_links("struct Item")
    assert resolver.deref_expr("Point", "0x4052a0") == "*((Point *)0x4052a0)"
    assert resolver.deref_expr("struct Item", "0x10") == "*((struct Item *)0x10)"


def test_field_shape_uses_dwarf_then_value(resolver: TypeResolver) -> None:
    assert resolver.field_shape("struct Vertex *", "0x0").kind == TypeKind.STRUCT_PTR
    assert not resolver.field_shape("int", "0x10").is_pointer
    assert resolver.field_shape("", "0x4052a0").is_pointer
    assert not resolver.field_shape("", "42").is_pointer


def test_field_shape_is_memoised_per_declared_type_but_not_per_value(
    resolver: TypeResolver,
) -> None:
    # A type that settles pointer-ness is resolved once and shared by every value.
    first = resolver.field_shape("struct Vertex *", "0x0")
    assert resolver.field_shape("struct Vertex *", "0x4052a0") is first
    assert resolver.field_shape("const int", "0x10") is resolver.field_shape("const int", "7")
    # A type that settles nothing (an enum is OTHER) still follows each value.
    assert resolver.field_shape("Color", "0x4052a0").is_pointer
    assert not resolver.field_shape("Color", "1").is_pointer
    assert resolver.field_shape("Color", "0x10").is_pointer


def test_struct_target_resolves_typedef(resolver: TypeResolver) -> None:
    assert resolver.struct_target("Vertex *", "struct X") == "struct Vertex"
    assert resolver.struct_target("struct Item *", "struct X") == "struct Item"


@pytest.mark.parametrize(
    ("decl", "nesting"),
    [
        ("struct Node *", 0),
        ("struct Link", 1),
        ("struct Holder", 2),
        ("int [8]", None),
        ("union U", 2),
        ("VertexRef", 0),  # a typedef that resolves to a pointer
        ("void (*)(int)", 0),  # function pointers are pointers
        ("Callback", 0),
        ("struct Vertex *[4]", 1),  # an array of pointers: direct elements
        ("Vertex", 1),
        ("struct Holder [2]", 2),  # an array of structs: the struct's own nesting
        ("struct Mixed", 2),  # the deepest pointer counts, not the shallowest
        ("const struct Link", 1),
        ("struct Item", None),
        ("Point", None),
        ("Count", None),
        ("Color", None),
        ("union Num", None),
        ("union {...}", 2),  # members folded away by ptype: assume the worst
    ],
)
def test_pointer_nesting(resolver: TypeResolver, decl: str, nesting: int | None) -> None:
    assert resolver.pointer_nesting(decl) == nesting


def test_pointer_nesting_is_memoised(resolver: TypeResolver, ptype: FakePtype) -> None:
    assert resolver.pointer_nesting("struct Holder") == 2
    assert resolver.pointer_nesting("struct Holder") == 2
    assert resolver.pointer_nesting("struct Holder [2]") == 2
    assert ptype.calls.count("struct Holder") == 1
    assert ptype.calls.count("struct Pair") == 1
