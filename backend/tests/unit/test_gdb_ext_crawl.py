"""``-tracelab-crawl`` against a fake ``gdb`` module: a bounded BFS over struct pointers."""

from __future__ import annotations

import json
from typing import Any

from .fake_gdb import (
    FakeField,
    FakeGdb,
    FakeType,
    FakeValue,
    int_type,
    load_extension,
    struct_type,
)

INT = int_type()
GUARD = 0x1000


def _node_type() -> FakeType:
    node = struct_type("Node")
    node.fields_list = [FakeField("key", INT), FakeField("next", node.pointer())]
    node.sizeof = 16
    return node


def _node(fake: FakeGdb, node: FakeType, addr: int, key: int, nxt: int) -> None:
    fake.heap[addr] = FakeValue(
        node,
        members={
            "key": FakeValue(INT, str(key), gdb=fake),
            "next": fake.pointer(node, nxt)
            if nxt
            else FakeValue(node.pointer(), "0x0", 0, gdb=fake),
        },
        gdb=fake,
    )


def _crawl(fake: FakeGdb, roots: list[list[Any]], **kw: Any) -> Any:
    ext = load_extension(fake)
    args = {"roots": roots, "skip": [], "max_nodes": 64, "low_guard": GUARD} | kw
    return ext.call("-tracelab-crawl", json.dumps(args))


def _ring(fake: FakeGdb) -> FakeType:
    """0x2000 -> 0x3000 -> 0x4000 -> 0x2000 (a cycle)."""
    node = _node_type()
    fake.types["struct Node"] = node
    _node(fake, node, 0x2000, 1, 0x3000)
    _node(fake, node, 0x3000, 2, 0x4000)
    _node(fake, node, 0x4000, 3, 0x2000)
    return node


def test_crawl_is_breadth_first_and_visits_a_cycle_once(fake_gdb: FakeGdb) -> None:
    _ring(fake_gdb)
    reply = _crawl(fake_gdb, [[0x2000, "struct Node", "head"]])
    assert reply["truncated"] is False
    blocks = reply["blocks"]
    assert [(b["address"], b["owner"]) for b in blocks] == [
        (0x2000, "head"),
        (0x3000, "head->next"),
        (0x4000, "head->next->next"),
    ]
    first = blocks[0]
    assert first["struct_type"] == "struct Node"
    assert first["readable"] is True
    assert first["fields"] == [
        {"name": "key", "kind": "int", "text": "1", "target": None, "target_type": None},
        {
            "name": "next",
            "kind": "pointer",
            "text": "0x3000",
            "target": 0x3000,
            "target_type": "struct Node",
        },
    ]
    assert fake_gdb.derefs.count(0x2000) == 1


def test_skipped_address_is_a_target_but_never_dereferenced(fake_gdb: FakeGdb) -> None:
    _ring(fake_gdb)
    reply = _crawl(fake_gdb, [[0x2000, "struct Node", "head"]], skip=[0x3000])
    assert [b["address"] for b in reply["blocks"]] == [0x2000]
    assert reply["blocks"][0]["fields"][1]["target"] == 0x3000
    assert 0x3000 not in fake_gdb.derefs


def test_node_budget_truncates(fake_gdb: FakeGdb) -> None:
    _ring(fake_gdb)
    reply = _crawl(fake_gdb, [[0x2000, "struct Node", "head"]], max_nodes=2)
    assert reply["truncated"] is True
    assert len(reply["blocks"]) == 2


def test_unreadable_block_does_not_stop_the_others(fake_gdb: FakeGdb) -> None:
    _ring(fake_gdb)
    fake_gdb.unreadable.add(0x3000)
    reply = _crawl(fake_gdb, [[0x3000, "struct Node", "a"], [0x4000, "struct Node", "b"]])
    by_addr = {b["address"]: b for b in reply["blocks"]}
    assert by_addr[0x3000]["readable"] is False
    assert by_addr[0x3000]["fields"] == []
    assert by_addr[0x4000]["readable"] is True
    assert 0x2000 in by_addr  # reached from 0x4000


def test_addresses_below_the_guard_are_not_followed(fake_gdb: FakeGdb) -> None:
    node = _node_type()
    fake_gdb.types["struct Node"] = node
    _node(fake_gdb, node, 0x2000, 1, 0x10)
    reply = _crawl(fake_gdb, [[0x2000, "struct Node", "head"]])
    assert [b["address"] for b in reply["blocks"]] == [0x2000]
    assert 0x10 not in fake_gdb.derefs


def test_unknown_type_is_an_unreadable_block(fake_gdb: FakeGdb) -> None:
    reply = _crawl(fake_gdb, [[0x2000, "struct Missing", "head"]])
    assert reply["blocks"] == [
        {
            "address": 0x2000,
            "struct_type": "struct Missing",
            "owner": "head",
            "readable": False,
            "fields": [],
        }
    ]
