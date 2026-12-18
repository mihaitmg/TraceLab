from __future__ import annotations

import os
import struct
from pathlib import Path

from tracelab.heap.journal import (
    HEADER_SIZE,
    MAGIC,
    RECORD_SIZE,
    VERSION,
    EventKind,
    JournalReader,
    LostFlag,
    SpillError,
    create_journal,
)

_HEADER = struct.Struct("<8sIIQQIIIIIIQ")
_RECORD = struct.Struct("<IBBHQQQQ")
_RESERVED_OFFSET = 24
_LOST_OFFSET = 32
_ATTACHED_OFFSET = 36
_INFLIGHT_OFFSET = 48
_LAPS_OFFSET = 52
_TCACHE_KEY_OFFSET = 56


def _journal(tmp_path: Path, capacity: int = 8) -> Path:
    path = tmp_path / "alloc.journal"
    create_journal(path, capacity)
    return path


def _write(
    path: Path,
    slot: int,
    kind: int = EventKind.MALLOC,
    *,
    commit: int | None = None,
    flags: int = 0,
    result: int = 0x405000,
    arg: int = 0,
    size: int = 16,
    caller: int = 0x401234,
) -> None:
    with path.open("r+b") as fh:
        fh.seek(HEADER_SIZE + slot * RECORD_SIZE)
        fh.write(
            _RECORD.pack(
                slot + 1 if commit is None else commit, kind, flags, 0, result, arg, size, caller
            )
        )


def _set(path: Path, offset: int, fmt: str, value: int) -> None:
    with path.open("r+b") as fh:
        fh.seek(offset)
        fh.write(struct.pack(fmt, value))


def _reserve(path: Path, count: int) -> None:
    _set(path, _RESERVED_OFFSET, "<Q", count)
    _set(path, _ATTACHED_OFFSET, "<I", 1)


def test_create_journal_writes_header_and_size(tmp_path: Path) -> None:
    path = _journal(tmp_path, capacity=10)
    data = path.read_bytes()
    assert len(data) == 64 + 40 * 10
    magic, version, record_size, capacity, reserved, lost, attached, order, *rest = (
        _HEADER.unpack_from(data)
    )
    _, inflight, laps, key = rest
    assert magic == MAGIC == b"TLJRNL1\0"
    assert version == VERSION == 3
    assert (laps, key) == (0, 0)
    assert record_size == RECORD_SIZE == 40
    assert capacity == 10
    assert (reserved, lost, attached, inflight) == (0, 0, 0, 0)
    assert order == 0x01020304


def test_read_new_returns_committed_records_in_slot_order_once(tmp_path: Path) -> None:
    path = _journal(tmp_path)
    for slot, size in enumerate((6, 24, 12)):
        _write(path, slot, size=size, result=0x405000 + 0x20 * slot)
    _reserve(path, 3)
    with JournalReader(path) as reader:
        batch = reader.read_new()
        assert [e.size for e in batch.events] == [6, 24, 12]
        assert batch.events[1].result == 0x405020
        assert batch.attached
        assert batch.lost == LostFlag(0)
        assert batch.corrupt is None
        assert not batch.stalled
        assert reader.read_new().events == ()


def test_read_new_stops_at_first_uncommitted_record(tmp_path: Path) -> None:
    path = _journal(tmp_path)
    _write(path, 0, size=1)
    _write(path, 1, size=2, commit=0)
    _write(path, 2, size=3)
    _reserve(path, 3)
    with JournalReader(path) as reader:
        first = reader.read_new()
        assert [e.size for e in first.events] == [1]
        assert first.stalled
        _write(path, 1, size=2)
        assert [e.size for e in reader.read_new().events] == [2, 3]


def test_reserved_beyond_capacity_reports_overflow(tmp_path: Path) -> None:
    path = _journal(tmp_path, capacity=2)
    _write(path, 0)
    _write(path, 1)
    _reserve(path, 5)
    with JournalReader(path) as reader:
        batch = reader.read_new()
        assert len(batch.events) == 2
        assert LostFlag.OVERFLOW in batch.lost


def test_lost_bits_written_by_the_shim_are_reported(tmp_path: Path) -> None:
    path = _journal(tmp_path)
    _set(path, _LOST_OFFSET, "<I", LostFlag.OVERFLOW | LostFlag.BEFORE_ATTACH)
    with JournalReader(path) as reader:
        lost = reader.read_new().lost
        assert LostFlag.OVERFLOW in lost
        assert LostFlag.BEFORE_ATTACH in lost


def test_lost_bits_the_shim_never_defines_are_ignored(tmp_path: Path) -> None:
    path = _journal(tmp_path)
    _set(path, _LOST_OFFSET, "<I", 0xFFFF_FFF8 | LostFlag.REENTRANT)
    with JournalReader(path) as reader:
        assert reader.read_new().lost == LostFlag.REENTRANT


def test_unattached_journal_reports_not_attached(tmp_path: Path) -> None:
    path = _journal(tmp_path)
    with JournalReader(path) as reader:
        assert not reader.read_new().attached


def test_bad_magic_or_decreasing_reserved_is_corrupt(tmp_path: Path) -> None:
    path = _journal(tmp_path)
    with path.open("r+b") as fh:
        fh.write(b"XXXXXXXX")
    with JournalReader(path) as reader:
        batch = reader.read_new()
        assert batch.corrupt is not None
        assert batch.events == ()

    other = tmp_path / "other"
    other.mkdir()
    path = _journal(other)
    _write(path, 0)
    _write(path, 1)
    _reserve(path, 2)
    with JournalReader(path) as reader:
        assert len(reader.read_new().events) == 2
        _reserve(path, 1)
        assert reader.read_new().corrupt is not None


def test_unknown_kind_is_corrupt_not_raised(tmp_path: Path) -> None:
    path = _journal(tmp_path)
    _write(path, 0)
    _write(path, 1, kind=99)
    _reserve(path, 2)
    with JournalReader(path) as reader:
        batch = reader.read_new()
        assert len(batch.events) == 1
        assert batch.corrupt is not None


def test_failed_flag_decodes(tmp_path: Path) -> None:
    path = _journal(tmp_path)
    _write(path, 0, kind=EventKind.REALLOC, flags=1, result=0, arg=0x405000, size=1 << 40)
    _write(path, 1, kind=EventKind.FREE, result=0, arg=0x405000, size=0)
    _reserve(path, 2)
    with JournalReader(path) as reader:
        first, second = reader.read_new().events
        assert first.failed
        assert first.kind is EventKind.REALLOC
        assert first.arg == 0x405000
        assert not second.failed
        assert second.kind is EventKind.FREE


def test_missing_file_is_corrupt(tmp_path: Path) -> None:
    with JournalReader(tmp_path / "absent") as reader:
        assert reader.read_new().corrupt is not None


def test_call_in_flight_at_a_stop_is_reported(tmp_path: Path) -> None:
    path = _journal(tmp_path)
    _reserve(path, 0)
    with JournalReader(path) as reader:
        assert not reader.read_new().in_flight
        _set(path, _INFLIGHT_OFFSET, "<I", 1)
        assert reader.read_new().in_flight
        _set(path, _INFLIGHT_OFFSET, "<I", 0)
        assert not reader.read_new().in_flight


def test_journal_truncated_under_the_reader_is_corrupt_not_a_crash(tmp_path: Path) -> None:
    """The traced program can open its journal: shrinking it must never fault the reader."""
    path = _journal(tmp_path)
    _reserve(path, 1)
    _write(path, 0)
    with JournalReader(path) as reader:
        assert len(reader.read_new().events) == 1
        _reserve(path, 2)
        _write(path, 1)
        os.truncate(path, 0)
        assert reader.read_new().corrupt is not None


def test_journal_path_swapped_after_open_is_never_reopened(tmp_path: Path) -> None:
    """The descriptor opened before the program ran is the only one ever read: a FIFO (or
    any other file) put at the path later is ignored instead of blocking the reader."""
    path = _journal(tmp_path)
    _reserve(path, 1)
    _write(path, 0)
    with JournalReader(path) as reader:
        replaced = tmp_path / "original"
        path.rename(replaced)
        os.mkfifo(path)
        batch = reader.read_new()
        assert batch.corrupt is None
        assert len(batch.events) == 1


def test_journal_that_is_not_a_regular_file_is_corrupt(tmp_path: Path) -> None:
    target = _journal(tmp_path)
    link = tmp_path / "link.journal"
    link.symlink_to(target)
    with JournalReader(link) as reader:
        assert reader.read_new().corrupt is not None
    fifo = tmp_path / "fifo.journal"
    os.mkfifo(fifo)
    with JournalReader(fifo) as reader:
        assert reader.read_new().corrupt is not None


# ----------------------------------------------------------------- v2 lap spill
def _record(slot: int, kind: int = EventKind.MALLOC, result: int = 0x405000) -> bytes:
    return _RECORD.pack(slot + 1, kind, 0, 0, result, 0, 16, 0x401234)


def _lap(results: list[int], kind: int = EventKind.MALLOC) -> bytes:
    return b"".join(_record(i, kind, r) for i, r in enumerate(results))


class Spill:
    """What the GDB extension hands back: every spilled lap from a given index."""

    def __init__(self) -> None:
        self.laps: list[bytes] = []
        self.calls: list[int] = []

    def __call__(self, from_lap: int) -> list[bytes]:
        self.calls.append(from_lap)
        return self.laps[from_lap:]


def _spill_lap(path: Path, spill: Spill, results: list[int]) -> None:
    """The extension's spill: copy the lap out, clear it, ``reserved = 0``, ``laps += 1``."""
    spill.laps.append(_lap(results))
    with path.open("r+b") as fh:
        fh.seek(HEADER_SIZE)
        fh.write(bytes(RECORD_SIZE * len(results)))
    _set(path, _RESERVED_OFFSET, "<Q", 0)
    _set(path, _LAPS_OFFSET, "<I", len(spill.laps))


def test_spilled_laps_replay_every_event_exactly_once_in_order(tmp_path: Path) -> None:
    path = _journal(tmp_path)
    spill = Spill()
    with JournalReader(path, spill=spill) as reader:
        for slot in range(3):
            _write(path, slot, result=0x1000 + slot)
        _reserve(path, 3)
        first = reader.read_new()
        _spill_lap(path, spill, [0x1000 + i for i in range(6)])  # 3 of them already read
        _spill_lap(path, spill, [0x2000 + i for i in range(6)])
        for slot in range(2):
            _write(path, slot, result=0x3000 + slot)
        _reserve(path, 2)
        second = reader.read_new()
        third = reader.read_new()
    assert [e.result for e in first.events] == [0x1000, 0x1001, 0x1002]
    assert [e.result for e in second.events] == [
        *(0x1000 + i for i in range(3, 6)),
        *(0x2000 + i for i in range(6)),
        0x3000,
        0x3001,
    ]
    assert second.corrupt is None
    assert second.laps == 2
    assert third.events == ()
    assert spill.calls == [0]


def test_the_tcache_key_the_shim_learned_is_reported(tmp_path: Path) -> None:
    path = _journal(tmp_path)
    _reserve(path, 0)
    with JournalReader(path) as reader:
        assert reader.read_new().tcache_key is None  # not learned (yet): 0
        _set(path, _TCACHE_KEY_OFFSET, "<Q", 0xD903FA0C9348E75F)
        assert reader.read_new().tcache_key == 0xD903FA0C9348E75F


def test_the_tcache_key_is_learned_only_once_the_shim_attached(tmp_path: Path) -> None:
    path = _journal(tmp_path)
    _set(path, _TCACHE_KEY_OFFSET, "<Q", 0xD903FA0C9348E75F)
    with JournalReader(path) as reader:
        assert reader.read_new().tcache_key is None  # no shim wrote it yet
        _reserve(path, 0)
        assert reader.read_new().tcache_key == 0xD903FA0C9348E75F


def test_a_tcache_key_that_changes_after_it_was_learned_corrupts_the_journal(
    tmp_path: Path,
) -> None:
    """The shim writes the key once; a later change is a stray store into the header."""
    for later in (0x1234, 0):
        path = _journal(tmp_path)
        _reserve(path, 0)
        _set(path, _TCACHE_KEY_OFFSET, "<Q", 0xD903FA0C9348E75F)
        with JournalReader(path) as reader:
            assert reader.read_new().corrupt is None
            _set(path, _TCACHE_KEY_OFFSET, "<Q", later)
            batch = reader.read_new()
            assert batch.corrupt is not None
            assert "tcache key" in batch.corrupt
            assert batch.tcache_key == 0xD903FA0C9348E75F
        path.unlink()


def test_a_v2_journal_is_unsupported(tmp_path: Path) -> None:
    path = _journal(tmp_path)
    _set(path, 8, "<I", 2)
    with JournalReader(path) as reader:
        assert reader.read_new().corrupt == "unsupported journal version 2"


def test_a_v1_journal_is_unsupported(tmp_path: Path) -> None:
    path = _journal(tmp_path)
    _set(path, 8, "<I", 1)
    with JournalReader(path) as reader:
        assert reader.read_new().corrupt == "unsupported journal version 1"


def test_a_bad_record_in_a_spilled_lap_is_corrupt(tmp_path: Path) -> None:
    path = _journal(tmp_path)
    spill = Spill()
    with JournalReader(path, spill=spill) as reader:
        spill.laps.append(_lap([0x1000], kind=99))
        _set(path, _LAPS_OFFSET, "<I", 1)
        assert reader.read_new().corrupt == "spilled journal lap 0 record 0 has unknown kind 99"


def test_an_incomplete_spilled_lap_is_corrupt(tmp_path: Path) -> None:
    path = _journal(tmp_path)
    spill = Spill()
    with JournalReader(path, spill=spill) as reader:
        spill.laps.append(_record(0) + _record(5))
        _set(path, _LAPS_OFFSET, "<I", 1)
        assert reader.read_new().corrupt == "spilled journal lap 0 record 1 is not committed"


def test_laps_without_a_spill_source_are_corrupt_never_skipped(tmp_path: Path) -> None:
    path = _journal(tmp_path)
    with JournalReader(path) as reader:
        _set(path, _LAPS_OFFSET, "<I", 1)
        assert reader.read_new().corrupt == "the journal spilled a lap but no spill source is set"


def test_lap_count_must_match_the_spill_source(tmp_path: Path) -> None:
    """A program can forge ``laps`` in its own memory: the debugger's count decides."""
    path = _journal(tmp_path)
    spill = Spill()
    with JournalReader(path, spill=spill) as reader:
        _set(path, _LAPS_OFFSET, "<I", 2)
        spill.laps.append(_lap([0x1000]))
        assert reader.read_new().corrupt == "journal header counts 2 laps, the debugger spilled 1"


def test_a_spill_failure_reported_by_the_debugger_is_corrupt(tmp_path: Path) -> None:
    path = _journal(tmp_path)

    def failing(from_lap: int) -> list[bytes]:
        raise SpillError("journal header changed under the debugger")

    with JournalReader(path, spill=failing) as reader:
        _set(path, _LAPS_OFFSET, "<I", 1)
        assert reader.read_new().corrupt == "journal header changed under the debugger"


def test_lap_counter_going_backwards_is_corrupt(tmp_path: Path) -> None:
    path = _journal(tmp_path)
    spill = Spill()
    with JournalReader(path, spill=spill) as reader:
        _spill_lap(path, spill, [0x1000])
        reader.read_new()
        _set(path, _LAPS_OFFSET, "<I", 0)
        assert reader.read_new().corrupt == "journal lap counter went backwards (1 -> 0)"
