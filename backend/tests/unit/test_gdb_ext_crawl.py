"""``-tracelab-crawl`` against a fake ``gdb`` module: a bounded BFS over struct pointers."""

from __future__ import annotations

import json
import struct
from typing import Any

import pytest

from .fake_gdb import (
    TYPE_CODE_ARRAY,
    FakeField,
    FakeGdb,
    FakeType,
    FakeValue,
    int_type,
    load_extension,
    struct_type,
    typedef,
)

INT = int_type()
GUARD = 0x1000


def _node_type(fake: FakeGdb) -> FakeType:
    node = struct_type("Node")
    node.fields_list = [FakeField("key", INT, bitpos=0), FakeField("next", node.pointer(), 64)]
    node.sizeof = 16
    fake.types["struct Node"] = node
    return node


def _node(fake: FakeGdb, addr: int, key: int, nxt: int) -> None:
    fake.write(addr, struct.pack("=i4xQ", key, nxt))


def _crawl(fake: FakeGdb, roots: list[list[Any]], **kw: Any) -> Any:
    ext = load_extension(fake)
    args = {"roots": roots, "skip": [], "max_nodes": 64, "low_guard": GUARD} | kw
    return ext.call("-tracelab-crawl", json.dumps(args))


def _ring(fake: FakeGdb) -> None:
    """0x2000 -> 0x3000 -> 0x4000 -> 0x2000 (a cycle)."""
    _node_type(fake)
    _node(fake, 0x2000, 1, 0x3000)
    _node(fake, 0x3000, -2, 0x4000)
    _node(fake, 0x4000, 3, 0x2000)


def test_crawl_is_breadth_first_compact_and_visits_a_cycle_once(fake_gdb: FakeGdb) -> None:
    _ring(fake_gdb)
    reply = _crawl(fake_gdb, [[0x2000, "struct Node"]])
    assert reply == {
        "layouts": {"struct Node": ["key", "next"]},
        "blocks": [
            [0x2000, "struct Node", ["1", "0x3000"]],
            [0x3000, "struct Node", ["-2", "0x4000"]],
            [0x4000, "struct Node", ["3", "0x2000"]],
        ],
        "truncated": False,
    }
    assert fake_gdb.reads.count(0x2000) == 1
    assert fake_gdb.derefs == []  # plain members decode from the block's bytes


def test_skipped_address_is_never_read(fake_gdb: FakeGdb) -> None:
    _ring(fake_gdb)
    reply = _crawl(fake_gdb, [[0x2000, "struct Node"]], skip=[0x3000])
    assert reply["blocks"] == [[0x2000, "struct Node", ["1", "0x3000"]]]
    assert 0x3000 not in fake_gdb.reads


def test_node_budget_truncates(fake_gdb: FakeGdb) -> None:
    _ring(fake_gdb)
    reply = _crawl(fake_gdb, [[0x2000, "struct Node"]], max_nodes=2)
    assert reply["truncated"] is True
    assert len(reply["blocks"]) == 2


def test_unreadable_block_does_not_stop_the_others(fake_gdb: FakeGdb) -> None:
    _ring(fake_gdb)
    fake_gdb.unreadable.add(0x3000)
    reply = _crawl(fake_gdb, [[0x3000, "struct Node"], [0x4000, "struct Node"]])
    by_addr = {address: texts for address, _, texts in reply["blocks"]}
    assert by_addr[0x3000] is None
    assert by_addr[0x4000] == ["3", "0x2000"]
    assert by_addr[0x2000] == ["1", "0x3000"]  # reached from 0x4000


def test_addresses_below_the_guard_are_not_followed(fake_gdb: FakeGdb) -> None:
    _node_type(fake_gdb)
    _node(fake_gdb, 0x2000, 1, 0x10)
    reply = _crawl(fake_gdb, [[0x2000, "struct Node"]])
    assert [address for address, _, _ in reply["blocks"]] == [0x2000]
    assert 0x10 not in fake_gdb.reads


def test_unknown_type_is_an_unreadable_block(fake_gdb: FakeGdb) -> None:
    reply = _crawl(fake_gdb, [[0x2000, "struct Missing"]])
    assert reply == {
        "layouts": {},
        "blocks": [[0x2000, "struct Missing", None]],
        "truncated": False,
    }


def test_roots_must_be_address_type_pairs(fake_gdb: FakeGdb) -> None:
    ext = load_extension(fake_gdb)
    args = {"roots": [[0x2000, "struct Node", "owner"]], "skip": [], "max_nodes": 1}
    with pytest.raises(fake_gdb.module.GdbError, match="pairs"):
        ext.call("-tracelab-crawl", json.dumps(args | {"low_guard": GUARD}))


def test_members_gdb_formats_are_read_from_the_block_lvalue(fake_gdb: FakeGdb) -> None:
    """Characters, char pointers, wide chars and bitfields keep GDB's own formatting."""
    char = int_type("char", 1)
    wchar = typedef("wchar_t", int_type("int"))
    name = FakeType(None, TYPE_CODE_ARRAY, 4, target_type=char)
    rec = struct_type("Rec")
    rec.fields_list = [
        FakeField("count", int_type("unsigned long", 8, signed=False), 0),
        FakeField("name", name, 64),
        FakeField("label", char.pointer(), 128),
        FakeField("wide", wchar, 192),
        FakeField("flag", INT, 224, bitsize=1),
    ]
    rec.sizeof = 32
    fake_gdb.types["struct Rec"] = rec
    fake_gdb.write(0x2000, struct.pack("=Q4s4xQii", 2**64 - 1, b"abc\0", 0x5000, 65, 1))
    texts = {"name": '"abc"', "label": '0x5000 "hi"', "wide": "65 L'A'", "flag": "1"}
    fake_gdb.heap[0x2000] = FakeValue(
        rec, members={k: FakeValue(INT, v) for k, v in texts.items()}, gdb=fake_gdb
    )
    reply = _crawl(fake_gdb, [[0x2000, "struct Rec"]])
    assert reply["layouts"] == {"struct Rec": ["count", "name", "label", "wide", "flag"]}
    assert reply["blocks"] == [
        [0x2000, "struct Rec", [str(2**64 - 1), '"abc"', '0x5000 "hi"', "65 L'A'", "1"]]
    ]
    assert fake_gdb.derefs == [0x2000]  # one lvalue for every formatted member


def test_a_link_through_a_const_pointer_is_followed(fake_gdb: FakeGdb) -> None:
    node = struct_type("Node")
    node.fields_list = [
        FakeField("key", INT, bitpos=0),
        FakeField("next", node.const().pointer(), 64),
    ]
    node.sizeof = 16
    fake_gdb.types["struct Node"] = node
    _node(fake_gdb, 0x2000, 1, 0x3000)
    _node(fake_gdb, 0x3000, 2, 0)
    reply = _crawl(fake_gdb, [[0x2000, "struct Node"]])
    assert reply["blocks"] == [
        [0x2000, "struct Node", ["1", "0x3000"]],
        [0x3000, "struct Node", ["2", "0x0"]],
    ]


def test_an_empty_gnu_struct_is_a_block_with_no_members(fake_gdb: FakeGdb) -> None:
    """``struct Empty {};`` has ``sizeof == 0``: nothing to read, and no crawl error."""
    empty = struct_type("Empty")
    empty.sizeof = 0
    fake_gdb.types["struct Empty"] = empty
    holder = struct_type("Holder", [("e", empty.pointer()), ("x", INT)])
    holder.fields_list[1].bitpos = 64
    holder.sizeof = 16
    fake_gdb.types["struct Holder"] = holder
    fake_gdb.write(0x2000, struct.pack("=Qi4x", 0x3000, 7))
    reply = _crawl(fake_gdb, [[0x2000, "struct Holder"]])
    assert reply["layouts"] == {"struct Holder": ["e", "x"], "struct Empty": []}
    assert reply["blocks"] == [
        [0x2000, "struct Holder", ["0x3000", "7"]],
        [0x3000, "struct Empty", []],
    ]
    assert 0x3000 not in fake_gdb.reads  # zero bytes are never asked for


def test_a_struct_of_only_a_zero_length_array_keeps_its_member(fake_gdb: FakeGdb) -> None:
    """``struct Tail { int items[0]; };`` is empty too, but its member is still printed."""
    items = FakeType(None, TYPE_CODE_ARRAY, 0, target_type=INT)
    tail = struct_type("Tail", [("items", items)])
    tail.sizeof = 0
    fake_gdb.types["struct Tail"] = tail
    fake_gdb.heap[0x3000] = FakeValue(tail, members={"items": FakeValue(items, "{}")}, gdb=fake_gdb)
    reply = _crawl(fake_gdb, [[0x3000, "struct Tail"]])
    assert reply["blocks"] == [[0x3000, "struct Tail", ["{}"]]]
    assert 0x3000 not in fake_gdb.reads


def test_an_unreadable_empty_struct_is_one_unreadable_block(fake_gdb: FakeGdb) -> None:
    """A zero-size block reads no bytes, so its lvalue is the first access that can fail."""
    items = FakeType(None, TYPE_CODE_ARRAY, 0, target_type=INT)
    tail = struct_type("Tail", [("items", items)])
    tail.sizeof = 0
    fake_gdb.types["struct Tail"] = tail
    _ring(fake_gdb)
    fake_gdb.unreadable.add(0x5000)
    reply = _crawl(fake_gdb, [[0x5000, "struct Tail"], [0x4000, "struct Node"]])
    by_addr = {address: texts for address, _, texts in reply["blocks"]}
    assert by_addr[0x5000] is None
    assert by_addr[0x4000] == ["3", "0x2000"]
