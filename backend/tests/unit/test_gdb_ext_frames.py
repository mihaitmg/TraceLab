"""``-tracelab-frames`` and ``-tracelab-symbols`` against a fake ``gdb`` module."""

from __future__ import annotations

import json

import pytest

from .fake_gdb import (
    SYMBOL_LOC_ARG,
    SYMBOL_LOC_BLOCK,
    SYMBOL_LOC_TYPEDEF,
    FakeBlock,
    FakeError,
    FakeFrame,
    FakeGdb,
    FakeSymbol,
    FakeValue,
    int_type,
    load_extension,
    struct_type,
)

INT = int_type()
NODE = struct_type("Node", [("value", INT)])
NODE_PTR = NODE.pointer()


def _stack(fake: FakeGdb) -> None:
    """``helper`` (user) <- ``qsort`` (foreign, no line info) <- ``main`` (user)."""
    main_fn = FakeSymbol("main", INT, 10, addr_class=SYMBOL_LOC_BLOCK)
    main_block = FakeBlock(
        [
            FakeSymbol("head", NODE_PTR, 11),
            FakeSymbol("local", NODE, 12),
            FakeSymbol("Alias", INT, 0, addr_class=SYMBOL_LOC_TYPEDEF),
        ],
        function=main_fn,
    )
    main = FakeFrame(
        "main",
        "target.c",
        14,
        main_block,
        values={
            "head": FakeValue(NODE_PTR, "0x4052a0", 0x4052A0),
            "local": FakeValue(NODE, "{value = 3}"),
        },
    )
    foreign = FakeFrame("qsort", "", 0, None, older_frame=main)
    helper_fn = FakeSymbol("helper", INT, 3, addr_class=SYMBOL_LOC_BLOCK)
    outer = FakeBlock(
        [FakeSymbol("n", INT, 3, is_argument=True, addr_class=SYMBOL_LOC_ARG)],
        function=helper_fn,
    )
    inner = FakeBlock([FakeSymbol("i", INT, 5)], superblock=outer)
    fake.newest = FakeFrame(
        "helper",
        "/abs/dir/target.c",
        6,
        inner,
        values={"n": FakeValue(INT, "7"), "i": FakeValue(INT, "2")},
        older_frame=foreign,
    )


def test_frames_lists_user_frames_leaf_first_without_selecting(fake_gdb: FakeGdb) -> None:
    _stack(fake_gdb)
    ext = load_extension(fake_gdb)
    reply = ext.call("-tracelab-frames", json.dumps({"source": "target.c", "max_frames": 64}))
    assert reply["truncated"] is False
    frames = reply["frames"]
    assert [(f["level"], f["func"], f["line"]) for f in frames] == [
        (0, "helper", 6),
        (2, "main", 14),
    ]
    assert frames[0]["fullname"] == "/work//abs/dir/target.c"
    helper_vars = [
        (v["name"], v["value"], v["is_argument"], v["decl_line"]) for v in frames[0]["variables"]
    ]
    # Innermost block first, then outward up to the function block (MI's order).
    assert helper_vars == [("i", "2", False, 5), ("n", "7", True, 3)]
    main_vars = {v["name"]: (v["type"], v["value"]) for v in frames[1]["variables"]}
    assert main_vars == {"head": ("struct Node *", "0x4052a0"), "local": ("struct Node", None)}


def test_frames_stops_at_the_frame_bound(fake_gdb: FakeGdb) -> None:
    _stack(fake_gdb)
    ext = load_extension(fake_gdb)
    reply = ext.call("-tracelab-frames", json.dumps({"source": "target.c", "max_frames": 2}))
    assert reply["truncated"] is True
    assert [f["func"] for f in reply["frames"]] == ["helper"]


def test_unreadable_variable_is_reported_like_mi(fake_gdb: FakeGdb) -> None:
    _stack(fake_gdb)
    assert fake_gdb.newest is not None
    del fake_gdb.newest.values["i"]
    ext = load_extension(fake_gdb)
    reply = ext.call("-tracelab-frames", json.dumps({"source": "target.c", "max_frames": 8}))
    value = reply["frames"][0]["variables"][0]["value"]
    assert value.startswith("<error reading variable: ")


def test_frames_rejects_malformed_arguments(fake_gdb: FakeGdb) -> None:
    ext = load_extension(fake_gdb)
    with pytest.raises(FakeError):
        ext.call("-tracelab-frames", "not json")
    with pytest.raises(FakeError):
        ext.call("-tracelab-frames", json.dumps({"source": "target.c", "max_frames": "x"}))


def test_symbols_reads_frame_zero_blocks_innermost_first(fake_gdb: FakeGdb) -> None:
    _stack(fake_gdb)
    ext = load_extension(fake_gdb)
    reply = ext.call("-tracelab-symbols")
    assert reply == {"function": "helper", "symbols": {"i": [5, False], "n": [3, True]}}


def test_a_frame_without_a_block_lists_no_variables(fake_gdb: FakeGdb) -> None:
    """GDB raises a plain ``RuntimeError`` (not ``gdb.error``) for a frame with no block."""
    fake_gdb.newest = FakeFrame("main", "main.c", 3, None, gdb=fake_gdb)
    ext = load_extension(fake_gdb)
    (frame,) = ext.call("-tracelab-frames", json.dumps({"source": "main.c", "max_frames": 8}))[
        "frames"
    ]
    assert frame["variables"] == []
    assert ext.call("-tracelab-symbols") == {"function": "main", "symbols": {}}
