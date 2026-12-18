from __future__ import annotations

import pytest

from tracelab.dwarf.alignment import pointee_alignment
from tracelab.dwarf.ptype_parser import (
    parse_ptype_fields,
    parse_ptype_offsets,
    ptype_tail,
    strip_qualifiers,
)
from tracelab.dwarf.type_resolver import UNKNOWN_NESTING, TypeKind, TypeResolver
from tracelab.gdb.errors import TraceCancelled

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
    "Handle": "type = void *",
    "Score": "type = int",
    "Text": "type = char *",
    "LinkRef": "type = struct Link {\n    int tag;\n    struct Link *next;\n} *",
    "struct Opaque": "type = struct Opaque {\n    <incomplete type>\n}",
    "union Hollow": "type = union Hollow {\n    <incomplete type>\n}",
}
_LINK_BODY = "type = struct Link {\n    int tag;\n    struct Link *next;\n}"
PTYPES |= {
    "LinkMaker": f"{_LINK_BODY} *(*)(int)",
    "LinkByValue": f"{_LINK_BODY} (*)(int)",
    "LinkArray": f"{_LINK_BODY} [4]",
    "LinkTable": f"{_LINK_BODY} *[4]",
    "LinkRows": f"{_LINK_BODY} (*)[4]",
    "LinkRef3": f"{_LINK_BODY} ***",
    "LinkRef2": f"{_LINK_BODY} **",
    "FixedRef": f"{_LINK_BODY} * const",
    "PointArray": "type = struct {\n    int x;\n    int y;\n} [2]",
    "ScoreArray": "type = int [4]",
    "struct Shelf": "type = struct Shelf {\n    LinkTable slots;\n}",
    "struct Maker": "type = struct Maker {\n    LinkMaker make;\n}",
}
PTYPES |= {
    "struct Pixel": "type = struct Pixel {\n    unsigned char rgb[3];\n}",
    "struct Frame": "type = struct Frame {\n    struct Pixel corner;\n    short w;\n}",
    "struct Loop": "type = struct Loop {\n    struct Loop inner;\n}",  # malformed
    "Byte": "type = unsigned char",
    "Iter": "type = char *",
}
PTYPES |= {
    "struct Packed": "type = struct Packed {\n    struct Packed *next;\n    short v;\n}",
    "struct Shifted": (
        "type = struct Shifted {\n    char c;\n    struct Shifted *next;\n    char pad[7];\n}"
    ),
    "struct Wrap": "type = struct Wrap {\n    struct Packed in;\n    int n;\n}",
    "struct Flags": "type = struct Flags {\n    char c;\n    int bits : 3;\n    short w;\n}",
    "struct Blind": "type = struct Blind {\n    struct Blind *next;\n}",
}


def _offsets(name: str, size: int, *lines: str) -> str:
    """``ptype /o`` as GDB prints it."""
    body = "\n".join(lines)
    return (
        f"/* offset      |    size */  type = {name} {{\n{body}\n\n"
        f"                               /* total size (bytes): {size:4} */\n"
        "                             }"
    )


PTYPES |= {
    # glibc's runtime unions: a typedef of an untagged union, and a tagged one.
    "pthread_mutex_t": "type = union {\n    struct __pthread_mutex_s __data;\n"
    "    char __size[40];\n    long __align;\n}",
    "union pthread_attr": "type = union pthread_attr {\n    char __size[56];\n    long __align;\n}",
    # ``typedef const union U ConstU;``: GDB prints the qualifier first.
    "ConstU": "type = const union U {\n    long l;\n    char *s;\n}",
}
PTYPES |= {
    "/o struct Item": _offsets(
        "struct Item",
        16,
        "/*      0      |       4 */    int id;",
        "/* XXX  4-byte hole      */",
        "/*      8      |       8 */    double score;",
    ),
    "/o struct Link": _offsets(
        "struct Link",
        16,
        "/*      0      |       4 */    int tag;",
        "/* XXX  4-byte hole      */",
        "/*      8      |       8 */    struct Link *next;",
    ),
    "/o struct Maker": _offsets(
        "struct Maker", 8, "/*      0      |       8 */    LinkMaker make;"
    ),
    "/o struct Frame": _offsets(
        "struct Frame",
        6,
        "/*      0      |       3 */    struct Pixel {",
        "/*      0      |       3 */        unsigned char rgb[3];",
        "",
        "                                   /* total size (bytes):    3 */",
        "                               } corner;",
        "/* XXX  1-byte hole      */",
        "/*      4      |       2 */    short w;",
    ),
    "/o struct Packed": _offsets(
        "struct Packed",
        10,
        "/*      0      |       8 */    struct Packed *next;",
        "/*      8      |       2 */    short v;",
    ),
    "/o struct Shifted": _offsets(
        "struct Shifted",
        16,
        "/*      0      |       1 */    char c;",
        "/*      1      |       8 */    struct Shifted *next;",
        "/*      9      |       7 */    char pad[7];",
    ),
    "/o struct Wrap": _offsets(
        "struct Wrap",
        16,
        "/*      0      |      10 */    struct Packed {",
        "/*      0      |       8 */        struct Packed *next;",
        "/*      8      |       2 */        short v;",
        "",
        "                                   /* total size (bytes):   10 */",
        "                               } in;",
        "/* XXX  2-byte hole      */",
        "/*     12      |       4 */    int n;",
    ),
    "/o struct Flags": _offsets(
        "struct Flags",
        4,
        "/*      0      |       1 */    char c;",
        "/*      1: 0   |       4 */    int bits : 3;",
        "/*      2      |       2 */    short w;",
    ),
}
"""``Lost``, ``struct Mystery`` and ``union Gone`` are names ``ptype`` cannot resolve."""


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


def test_parse_ptype_fields_keeps_the_members_of_untagged_aggregates() -> None:
    dump = (
        "type = struct Box {\n    int w;\n    union {\n"
        "        int a;\n        float b;\n    } u;\n}"
    )
    assert parse_ptype_fields(dump) == {"w": "int", "u": "union { int a; float b; }"}


DEEP = """\
type = struct Deep {
    int a;
    union {
        int b;
        float c;
    };
    struct {
        int *p;
        struct {...} mid;
    } slots[3];
    struct {
        int x;
    } *ptr;
    enum {
        OFF = 0,
        ON = 1
    } state;
    unsigned int flag : 3;
    struct {
        int y;
    };
}"""
"""``ptype`` as GDB prints it: the members of a third nesting level are folded."""


def test_parse_ptype_fields_names_unnamed_members_and_reads_their_declarators() -> None:
    assert parse_ptype_fields(DEEP) == {
        "a": "int",
        "<anonymous 1>": "union { int b; float c; }",
        "slots": "struct { int *p; struct {...} mid; }[3]",
        "ptr": "struct { int x; } *",
        "state": "enum { OFF = 0, ON = 1 }",
        "flag": "unsigned int",
        "<anonymous 2>": "struct { int y; }",
    }


def test_parse_ptype_fields_reads_declarators_in_parentheses() -> None:
    dump = (
        "type = struct Grid {\n    int (*mat)[4];\n    void (*run)(void *);\n"
        "    int (*table[2])(int, int);\n    struct Grid *(*rows)[2];\n"
        "    void (*(*pick)(int))(void *);\n    void (**hooks)(void);\n"
        "    struct {\n        int x;\n    } (*cells)[3];\n    char tail[];\n}"
    )
    assert parse_ptype_fields(dump) == {
        "mat": "int (*)[4]",
        "run": "void (*)(void *)",
        "table": "int (*[2])(int, int)",
        "rows": "struct Grid *(*)[2]",
        "pick": "void (*(*)(int))(void *)",
        "hooks": "void (**)(void)",
        "cells": "struct { int x; } (*)[3]",
        "tail": "char[]",
    }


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
        ("LinkRef2", TypeKind.STRUCT_PTR_ARRAY, "struct Link"),
        ("FixedRef", TypeKind.STRUCT_PTR, "struct Link"),
        # A struct body in the dump is the type's only when nothing but stars follows it.
        ("LinkMaker", TypeKind.OTHER, "LinkMaker"),
        ("LinkByValue", TypeKind.OTHER, "LinkByValue"),
        ("LinkArray", TypeKind.OTHER, "LinkArray"),
        ("LinkTable", TypeKind.OTHER, "LinkTable"),
        ("LinkRows", TypeKind.OTHER, "LinkRows"),
        ("LinkRef3", TypeKind.OTHER, "LinkRef3"),
        # The same shapes spelled out.
        ("struct Item *(*)(int)", TypeKind.OTHER, "struct Item *(*)(int)"),
        ("struct Item (*)(int)", TypeKind.OTHER, "struct Item (*)(int)"),
        ("struct Item (*)[4]", TypeKind.OTHER, "struct Item (*)[4]"),
        ("struct Item [4]", TypeKind.OTHER, "struct Item [4]"),
        ("struct Item *[4]", TypeKind.OTHER, "struct Item *[4]"),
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


@pytest.mark.parametrize(
    ("decl", "levels", "pointee"),
    [
        ("Vertex *", 1, "struct Vertex"),
        ("const struct Link *", 1, "struct Link"),
        ("union U *", 1, "union U"),
        ("union Hollow *", 1, "union Hollow"),  # incomplete: still a union to crawl
        ("struct Link **", 2, "struct Link"),
        ("union U **", 2, "union U"),
        ("struct Link * const *", 2, "struct Link"),
        ("void *", 1, None),
        ("Color *", 1, None),  # an enum
        ("enum Color *", 1, None),
        ("int *", 1, None),
        ("int **", 2, None),
        ("struct Link **", 1, None),  # a table, not a struct
        ("struct Link ***", 2, None),  # a table of tables
        ("struct Link *", 2, None),
        ("LinkRef", 1, None),  # a pointer typedef has no star of its own to strip
        ("Mystery *", 1, None),  # nothing ptype can resolve
        ("struct { int x; } *", 1, None),
        ("void (*)(int)", 1, None),
        ("pthread_mutex_t *", 1, None),  # runtime state, never a user card
        ("union pthread_attr *", 1, None),
        ("ConstU *", 1, "ConstU"),
        ("const ConstU **", 2, "ConstU"),
    ],
)
def test_pointee_aggregate_strips_exactly_the_given_stars(
    resolver: TypeResolver, decl: str, levels: int, pointee: str | None
) -> None:
    assert resolver.pointee_aggregate(decl, levels) == pointee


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
        ("union { int a; float b; }", None),
        ("struct { int a; struct { int b; }; }", None),
        ("struct { struct {...} mid; }", 3),
        ("struct { int a; char *s; }", 1),
        ("union { long l; char *s; }", 2),
        ("struct { int a; char *s; }[3]", 1),
        ("struct { int a; }[3]", None),
        ("struct { int a; } *", 0),
        ("struct { int a; } *[2]", 1),
        ("int (*)[4]", 0),  # one pointer, not an array of them
        ("int (*[2])[4]", 1),
        ("int (*[2])(int, int)", 1),
        ("void (*(*)(int))(void *)", 0),
        ("struct { int x; } (*)[3]", 0),
        ("struct {  }", 2),  # no member could be read
        ("enum { OFF = 0, ON = 1 }", None),
        ("LinkMaker", 0),
        ("LinkByValue", 0),  # a function pointer, whatever the function returns
        ("LinkRows", 0),
        ("LinkRef3", 0),
        ("LinkArray", 1),
        ("LinkTable", 1),  # an array of pointers is no single pointer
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


@pytest.mark.parametrize(
    "decl",
    ["Lost", "struct Mystery", "union Gone", "struct Opaque", "union Hollow", "", "Lost [4]"],
)
def test_unresolvable_types_may_hide_a_pointer(resolver: TypeResolver, decl: str) -> None:
    """Unknown is never "holds no pointer": a failed ``ptype`` may hide one anywhere."""
    assert resolver.pointer_nesting(decl) == UNKNOWN_NESTING


@pytest.mark.parametrize(
    ("decl", "aims"),
    [
        ("void *", True),
        ("struct Link *", True),  # a struct that holds pointers
        ("struct Vertex **", True),
        ("struct Mystery *", True),  # layout unknown
        ("union U *", True),
        ("Handle", True),  # typedef void *Handle;
        ("Vertex **", True),
        ("LinkRef", True),  # a typedef of a pointer to a struct holding pointers
        ("Lost", True),  # unresolvable: it may be any pointer
        ("union Gone", True),
        ("", True),
        ("char *", False),
        ("Text", False),  # typedef char *Text;
        ("Count *", False),
        ("struct Item *", False),  # a struct without pointers
        ("union Num *", False),
        ("int", False),
        ("Score", False),  # typedef int Score;
        ("Count", False),
        ("Color", False),
        ("void (*)(int)", False),
        ("struct Link *[4]", False),  # an array value is no single pointer
        ("struct { int a[2]; } *", False),
        ("int (*)[4]", False),
        ("char *(*)[4]", True),
        ("struct Link (*)[4]", True),
        ("struct Item (*)[4]", False),
        ("struct { char *s; } (*)[3]", True),
        ("int (**)[4]", True),
        ("void (**)(int)", False),  # code addresses lead to no block
        ("struct { char *s[2]; } *", True),
    ],
)
def test_points_at_pointers_resolves_typedefs_and_assumes_the_worst(
    resolver: TypeResolver, decl: str, aims: bool
) -> None:
    assert resolver.points_at_pointers(decl) is aims


def test_points_at_pointers_queries_each_spelling_once(
    resolver: TypeResolver, ptype: FakePtype
) -> None:
    for _ in range(3):
        assert resolver.points_at_pointers("Handle")
        assert resolver.points_at_pointers("Lost")
        assert not resolver.points_at_pointers("Score")
    assert ptype.calls.count("Handle") == 1
    assert ptype.calls.count("Lost") == 1
    assert ptype.calls.count("Score") == 1


@pytest.mark.parametrize(
    ("decl", "spelled"),
    [
        ("LinkArray", "struct Link [4]"),
        ("LinkTable", "struct Link *[4]"),
        ("PointArray", "struct { int x; int y; } [2]"),
        ("ScoreArray", "ScoreArray"),  # only struct arrays hide links
        ("LinkRef", "LinkRef"),
        ("LinkRows", "LinkRows"),
        ("Vertex", "Vertex"),
        ("struct Link *[2]", "struct Link *[2]"),
        ("Lost", "Lost"),
    ],
)
def test_spelled_array(resolver: TypeResolver, decl: str, spelled: str) -> None:
    assert resolver.spelled_array(decl) == spelled


def test_struct_links_through_typedefs(resolver: TypeResolver) -> None:
    assert resolver.has_struct_links("struct Shelf")
    assert not resolver.has_struct_links("struct Maker")  # it returns a struct, it holds none


def test_a_pointer_typedef_has_no_layout_of_its_own(resolver: TypeResolver) -> None:
    """``*((LinkRef3 *)p)`` is a pointer: it must not be read as the struct it leads to."""
    assert resolver.struct_fields("LinkRef3") == {}
    assert resolver.deref_expr("LinkRef3", "0x4052a0") == "*((LinkRef3 *)0x4052a0)"


@pytest.mark.parametrize(
    ("decl", "pointer"),
    [
        ("struct { int *p; }", False),
        ("struct { int *p; }[2]", False),
        ("struct { int a; } *", True),
        ("union { int *p; } **", True),
    ],
)
def test_untagged_aggregates_are_pointers_by_their_declarator_alone(
    resolver: TypeResolver, ptype: FakePtype, decl: str, pointer: bool
) -> None:
    assert resolver.field_shape(decl, "<unreadable>").is_pointer is pointer
    assert ptype.calls == []  # GDB cannot look up a type that has no name


@pytest.mark.parametrize(
    ("decl", "expected"),
    [
        ("void (*)(void *)", True),
        ("void (*const)(void *)", True),
        ("int (*)(int (*)(int))", True),
        ("void (*(*)(int))(void *)", True),  # returns a function pointer
        ("Callback", True),
        ("Action *", True),
        ("NodeMaker", True),
        ("NodeByValue", True),
        ("NodeRows", False),
        ("NodeMakers", False),  # a table of function pointers is data
        ("void_fn", True),
        ("void *", False),
        ("int (*)[4]", False),
        ("void (**)(void *)", False),  # a table of function pointers is data
        ("int (**)(int (*)(int))", False),
        ("int (*[2])(int (*)(int))", False),
        ("Callback *", False),
        ("char *", False),
        ("struct Node *", False),
        ("Lost", False),
        ("", False),
    ],
)
def test_is_function_pointer(decl: str, expected: bool) -> None:
    dumps = {
        "void_fn": "type = void (*)(void)",
        "Callback": "type = void (*)(void *)",
        "Callback *": "type = void (**)(void *)",
        "Action": "type = void (void *)",
        "Action *": "type = void (*)(void *)",
        "NodeMaker": "type = struct Node {\n    void (*run)(void *);\n} *(*)(int)",
        "NodeByValue": "type = struct Node {\n    void (*run)(void *);\n} (*)(int)",
        "NodeRows": "type = struct Node {\n    void (*run)(void *);\n} (*)[4]",
        "NodeMakers": "type = struct Node {\n    void (*run)(void *);\n} *(**)(int)",
        "struct Node": "type = struct Node {\n    void (*run)(void *);\n}",
    }
    assert TypeResolver(lambda name: dumps.get(name, "")).is_function_pointer(decl) is expected


def test_ptype_abort_propagates() -> None:
    def aborting(_type_name: str) -> str:
        raise TraceCancelled("cancelled")

    with pytest.raises(TraceCancelled):
        TypeResolver(aborting).pointer_nesting("struct Holder")


def test_failed_ptype_degrades_the_type_to_unknown_nesting() -> None:
    def failing(_type_name: str) -> str:
        raise RuntimeError("bad console record")

    assert TypeResolver(failing).pointer_nesting("struct Holder") == UNKNOWN_NESTING


@pytest.mark.parametrize(
    ("decl", "alignment"),
    [
        ("int *", 4),
        ("const short *", 2),
        ("char *", 1),
        ("Byte *", 1),
        ("Count *", 8),
        ("Iter", 1),
        ("int **", 8),
        ("struct Link ***", 8),
        ("struct Link *", 8),
        ("LinkRef", 8),
        ("struct Pixel *", 1),
        ("struct Frame *", 2),  # the widest member, nested ones included
        ("struct Item *", 8),
        ("struct Maker *", 8),  # a function pointer member
        # A packed struct may stand at any address, whichever way its layout shows it.
        ("struct Packed *", 1),  # its size is no multiple of its widest member
        ("struct Shifted *", 1),  # a member is off its own alignment
        ("struct Packed **", 8),  # the pointers themselves are not packed
        ("struct Wrap *", 4),  # one held by value constrains nothing
        ("struct Flags *", 2),  # nor does a bit-field
        ("struct Blind *", 1),  # no offsets to prove anything by
        # Nothing is known about these, so any address is possible.
        ("void *", 1),
        ("struct Mystery *", 1),
        ("Lost", 1),
        ("union U *", 1),
        ("void (*)(int)", 1),
        ("struct Loop *", 1),
    ],
)
def test_pointee_alignment(resolver: TypeResolver, decl: str, alignment: int) -> None:
    assert pointee_alignment(resolver, decl) == alignment


def test_parse_ptype_offsets_reads_the_structs_own_members_only() -> None:
    assert parse_ptype_offsets(PTYPES["/o struct Wrap"]) == ([0, 12], 16)
    assert parse_ptype_offsets(PTYPES["/o struct Flags"]) == ([0, None, 2], 4)
    assert parse_ptype_offsets("type = int") is None
    assert parse_ptype_offsets("") is None


def test_alignment_asks_for_offsets_once_per_struct(
    resolver: TypeResolver, ptype: FakePtype
) -> None:
    assert [pointee_alignment(resolver, "struct Link *") for _ in range(3)] == [8, 8, 8]
    assert ptype.calls.count("/o struct Link") == 1
