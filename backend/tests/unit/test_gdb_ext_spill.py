"""The extension's journal spill against a fake ``gdb``: laps leave the file only whole."""

from __future__ import annotations

import base64
import json
import struct
from typing import Any

import pytest

from tracelab.gdb.extension import journal_layout
from tracelab.heap.journal import (
    HEADER_SIZE,
    LAPS_OFFSET,
    RECORD_SIZE,
    LostFlag,
    create_journal,
)

from .fake_gdb import FakeFrame, FakeGdb, FakeValue, LoadedExtension, int_type, load_extension
from .test_journal import _lap

HDR = 0x10000
CAPACITY = 8


def _arm(fake: FakeGdb, *, max_records: int = 1_000) -> LoadedExtension:
    ext = load_extension(fake)
    layout = journal_layout(CAPACITY, max_records)
    assert ext.call("-tracelab-journal-arm", json.dumps(layout)) == {"armed": True}
    return ext


def _memory(fake: FakeGdb, tmp_path: Any) -> None:
    """The journal mapped at ``HDR`` in the fake inferior; ``hdr`` is the hook's argument."""
    path = tmp_path / "alloc.journal"
    create_journal(path, CAPACITY)
    fake.memory_base = HDR
    fake.memory = bytearray(path.read_bytes())
    fake.symbols_present.add("__tracelab_journal_spill")
    hdr = FakeValue(int_type("long", 8), hex(HDR), HDR)
    fake.newest = FakeFrame("__tracelab_journal_spill", "", 0, None, values={"hdr": hdr})


def _fill(fake: FakeGdb, results: list[int], *, commit_all: bool = True) -> None:
    lap = bytearray(_lap(results))
    if not commit_all:
        struct.pack_into("<I", lap, (len(results) - 1) * RECORD_SIZE, 0)
    fake.write(HDR + HEADER_SIZE, bytes(lap))
    fake.write(HDR + 24, struct.pack("<Q", len(results)))


def _header(fake: FakeGdb, offset: int, fmt: str) -> int:
    (value,) = struct.unpack_from(fmt, fake.memory, offset)
    return int(value)


def _hit(fake: FakeGdb) -> bool:
    (breakpoint,) = fake.breakpoints
    assert breakpoint.internal is True
    stopped: bool = breakpoint.stop()
    return stopped


def _fetch(ext: LoadedExtension, from_lap: int, max_laps: int = 8) -> dict[str, Any]:
    reply: dict[str, Any] = ext.call(
        "-tracelab-journal-spill", json.dumps({"from_lap": from_lap, "max_laps": max_laps})
    )
    return reply


def test_a_whole_lap_is_spilled_cleared_and_counted(fake_gdb: FakeGdb, tmp_path: Any) -> None:
    _memory(fake_gdb, tmp_path)
    ext = _arm(fake_gdb)
    _fill(fake_gdb, [0x1000 + i for i in range(6)])
    assert _hit(fake_gdb) is False  # never stops the program
    assert _header(fake_gdb, 24, "<Q") == 0  # reserved
    assert _header(fake_gdb, LAPS_OFFSET, "<I") == 1
    assert bytes(fake_gdb.memory[HEADER_SIZE : HEADER_SIZE + 6 * RECORD_SIZE]) == bytes(240)
    reply = _fetch(ext, 0)
    assert set(reply) == {"laps", "records", "error"}
    assert reply["laps"] == 1
    assert reply["error"] is None
    assert [base64.b64decode(r) for r in reply["records"]] == [_lap([0x1000 + i for i in range(6)])]


def test_a_lap_with_a_reserved_but_uncommitted_record_is_left_alone(
    fake_gdb: FakeGdb, tmp_path: Any
) -> None:
    _memory(fake_gdb, tmp_path)
    _arm(fake_gdb)
    _fill(fake_gdb, [0x1000 + i for i in range(6)], commit_all=False)
    before = bytes(fake_gdb.memory)
    assert _hit(fake_gdb) is False
    assert bytes(fake_gdb.memory) == before  # no reset: the next append calls again


def test_past_the_cap_the_journal_overflows_instead_of_dropping_a_lap(
    fake_gdb: FakeGdb, tmp_path: Any
) -> None:
    _memory(fake_gdb, tmp_path)
    ext = _arm(fake_gdb, max_records=8)
    _fill(fake_gdb, [0x1000 + i for i in range(6)])
    _hit(fake_gdb)
    _fill(fake_gdb, [0x2000 + i for i in range(6)])  # 12 > 8 records: capped
    before = bytes(fake_gdb.memory[HEADER_SIZE:])
    _hit(fake_gdb)
    assert bytes(fake_gdb.memory[HEADER_SIZE:]) == before  # the unread lap stays put
    assert _header(fake_gdb, 24, "<Q") == 6
    assert _header(fake_gdb, 32, "<I") & LostFlag.OVERFLOW
    assert _header(fake_gdb, LAPS_OFFSET, "<I") == 1
    assert len(_fetch(ext, 0)["records"]) == 1  # the lap held before the cap is still served


def test_the_cap_bounds_the_records_held_not_the_records_ever_spilled(
    fake_gdb: FakeGdb, tmp_path: Any
) -> None:
    _memory(fake_gdb, tmp_path)
    ext = _arm(fake_gdb, max_records=12)
    # 24 records spilled in all; a lap is held only until it is fetched.
    for lap in range(4):
        _fill(fake_gdb, [0x1000 * (lap + 1) + i for i in range(6)])
        _hit(fake_gdb)
        reply = _fetch(ext, lap)
        assert len(reply["records"]) == 1
    assert _header(fake_gdb, LAPS_OFFSET, "<I") == 4
    assert not _header(fake_gdb, 32, "<I") & LostFlag.OVERFLOW


def test_a_fetched_lap_no_longer_counts_against_the_cap(fake_gdb: FakeGdb, tmp_path: Any) -> None:
    _memory(fake_gdb, tmp_path)
    ext = _arm(fake_gdb, max_records=8)
    _fill(fake_gdb, [0x1000 + i for i in range(6)])
    _hit(fake_gdb)
    assert len(_fetch(ext, 0)["records"]) == 1
    _fill(fake_gdb, [0x2000 + i for i in range(6)])  # 6 records held, not 12
    _hit(fake_gdb)
    assert not _header(fake_gdb, 32, "<I") & LostFlag.OVERFLOW
    assert len(_fetch(ext, 1)["records"]) == 1


def test_a_fetched_lap_is_handed_out_once(fake_gdb: FakeGdb, tmp_path: Any) -> None:
    _memory(fake_gdb, tmp_path)
    ext = _arm(fake_gdb)
    for lap in range(3):
        _fill(fake_gdb, [0x1000 * (lap + 1) + i for i in range(6)])
        _hit(fake_gdb)
    assert len(_fetch(ext, 0, max_laps=2)["records"]) == 2
    with pytest.raises(fake_gdb.module.GdbError, match="not held"):
        _fetch(ext, 1)  # lap 1 went out with the first page
    assert len(_fetch(ext, 2)["records"]) == 1
    assert _fetch(ext, 3)["records"] == []


def test_an_uncommitted_last_record_skips_reading_the_lap(fake_gdb: FakeGdb, tmp_path: Any) -> None:
    _memory(fake_gdb, tmp_path)
    _arm(fake_gdb)
    _fill(fake_gdb, [0x1000 + i for i in range(6)], commit_all=False)
    fake_gdb.reads.clear()
    _hit(fake_gdb)
    assert HDR + HEADER_SIZE not in fake_gdb.reads  # only the last commit word was read


def test_fetched_laps_are_dropped_and_pages_are_bounded(fake_gdb: FakeGdb, tmp_path: Any) -> None:
    _memory(fake_gdb, tmp_path)
    ext = _arm(fake_gdb)
    for lap in range(3):
        _fill(fake_gdb, [0x1000 * (lap + 1) + i for i in range(6)])
        _hit(fake_gdb)
    assert len(_fetch(ext, 0, max_laps=2)["records"]) == 2
    assert len(_fetch(ext, 2)["records"]) == 1
    with pytest.raises(fake_gdb.module.GdbError, match="not held"):
        _fetch(ext, 0)  # laps 0-1 were dropped once lap 2 was asked for


def test_a_forged_header_is_an_error_not_a_spill(fake_gdb: FakeGdb, tmp_path: Any) -> None:
    _memory(fake_gdb, tmp_path)
    ext = _arm(fake_gdb)
    fake_gdb.write(HDR + 16, struct.pack("<Q", 1 << 40))  # capacity forged by the program
    _fill(fake_gdb, [0x1000])
    assert _hit(fake_gdb) is False
    assert _fetch(ext, 0)["error"] == "journal header changed under the debugger"


def test_a_binary_without_the_hook_is_not_armed(fake_gdb: FakeGdb) -> None:
    ext = load_extension(fake_gdb)
    reply = ext.call("-tracelab-journal-arm", json.dumps(journal_layout(CAPACITY, 64)))
    assert reply == {"armed": False}
    assert fake_gdb.breakpoints == []
