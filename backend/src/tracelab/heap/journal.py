"""Allocator journal ABI (v1), shared with ``sandbox/shim/alloc_journal.c``.

The trace binary is linked with a shim that appends one fixed-size record per
allocator call made from the user's code into a ``MAP_SHARED`` file the backend
presized. At each GDB stop (all threads halted) the backend reads the records
committed since the previous stop through its own read-only ``mmap``: no GDB
round trip. The module is pure: no GDB, sandbox or subprocess dependency.

Header (64 bytes, little-endian)::

    0 magic[8]  8 version:u32  12 record_size:u32  16 capacity:u64
    24 reserved:u64 (next slot, shim)  32 lost:u32 (shim)  36 attached:u32 (shim)
    40 byte_order:u32  44 pointer_size:u32 (shim)
    48 inflight:u32 (shim: wrapper calls between entry and return)  52..63 zero

Record (40 bytes)::

    0 commit:u32 (slot + 1, stored last)  4 kind:u8  5 flags:u8  6 pad:u16
    8 result:u64  16 arg:u64  24 size:u64  32 caller:u64
"""

from __future__ import annotations

import mmap
import os
import struct
from dataclasses import dataclass
from enum import IntEnum, IntFlag
from pathlib import Path
from types import TracebackType

MAGIC = b"TLJRNL1\0"
VERSION = 1
HEADER_SIZE = 64
RECORD_SIZE = 40
BYTE_ORDER_MARK = 0x01020304

_HEADER = struct.Struct("<8sIIQQIIIII12x")
_RECORD = struct.Struct("<IBBHQQQQ")
_FLAG_FAILED = 0x1


class EventKind(IntEnum):
    MALLOC = 1
    CALLOC = 2
    REALLOC = 3
    REALLOCARRAY = 4
    FREE = 5
    STRDUP = 6
    STRNDUP = 7
    GETDELIM = 8
    ASPRINTF = 9
    REALPATH = 10
    ALIGNED = 11


REALLOCATING_KINDS = frozenset({EventKind.REALLOC, EventKind.REALLOCARRAY, EventKind.GETDELIM})
ALLOCATING_KINDS = frozenset(
    {
        EventKind.MALLOC,
        EventKind.CALLOC,
        EventKind.STRDUP,
        EventKind.STRNDUP,
        EventKind.ASPRINTF,
        EventKind.REALPATH,
        EventKind.ALIGNED,
    }
)
_KNOWN_KINDS = frozenset(int(kind) for kind in EventKind)


class LostFlag(IntFlag):
    """Why the journal may be missing events (the shim's ``lost`` bit set)."""

    OVERFLOW = 1
    REENTRANT = 2
    BEFORE_ATTACH = 4
    CHILD = 8


@dataclass(frozen=True, slots=True)
class JournalEvent:
    kind: EventKind
    failed: bool
    result: int
    arg: int
    size: int
    caller: int


@dataclass(frozen=True, slots=True)
class JournalBatch:
    events: tuple[JournalEvent, ...]
    attached: bool
    lost: LostFlag
    corrupt: str | None
    in_flight: bool = False
    """A wrapper call was between entry and return at this stop (a signal handler or
    a library callback interrupted it): the ledger may lag the real heap."""
    stalled: bool = False
    """A reserved record is not committed yet (its thread halted mid-write)."""


def create_journal(path: Path, capacity: int) -> None:
    """Create ``path`` presized for ``capacity`` records, header written.

    The inferior never extends the file, so ``RLIMIT_FSIZE`` cannot trigger.
    """
    if capacity <= 0:
        raise ValueError(f"journal capacity must be positive, got {capacity}")
    header = _HEADER.pack(MAGIC, VERSION, RECORD_SIZE, capacity, 0, 0, 0, BYTE_ORDER_MARK, 0, 0)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.ftruncate(fd, HEADER_SIZE + RECORD_SIZE * capacity)
        os.pwrite(fd, header, 0)
    finally:
        os.close(fd)


class JournalReader:
    """Incremental reader over a journal file (read-only ``mmap``, opened lazily)."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._map: mmap.mmap | None = None
        self._capacity = 0
        self._next = 0
        self._last_reserved = 0
        self._corrupt: str | None = None
        self._in_flight = False

    def __enter__(self) -> JournalReader:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        if self._map is not None:
            self._map.close()
            self._map = None

    def read_new(self) -> JournalBatch:
        """Return the records committed since the previous call, in slot order."""
        if self._corrupt is not None:
            return self._batch((), False, LostFlag(0))
        view = self._open()
        if view is None:
            return self._batch((), False, LostFlag(0))
        _, _, _, _, reserved, lost_bits, attached, _, _, inflight = _HEADER.unpack_from(view, 0)
        self._in_flight = inflight != 0
        lost = LostFlag(lost_bits & 0xF)
        if reserved < self._last_reserved:
            self._corrupt = (
                f"journal slot counter went backwards ({self._last_reserved} -> {reserved})"
            )
            return self._batch((), bool(attached), lost)
        self._last_reserved = reserved
        if reserved > self._capacity:
            lost |= LostFlag.OVERFLOW
        end = min(reserved, self._capacity)
        events: list[JournalEvent] = []
        while self._next < end:
            offset = HEADER_SIZE + self._next * RECORD_SIZE
            commit, kind, flags, _, result, arg, size, caller = _RECORD.unpack_from(view, offset)
            if commit != self._next + 1:
                break  # A thread halted mid-write: read it at the next stop.
            if kind not in _KNOWN_KINDS:
                self._corrupt = f"journal record {self._next} has unknown kind {kind}"
                break
            events.append(
                JournalEvent(
                    kind=EventKind(kind),
                    failed=bool(flags & _FLAG_FAILED),
                    result=result,
                    arg=arg,
                    size=size,
                    caller=caller,
                )
            )
            self._next += 1
        return self._batch(tuple(events), bool(attached), lost, stalled=self._next < end)

    def _batch(
        self,
        events: tuple[JournalEvent, ...],
        attached: bool,
        lost: LostFlag,
        *,
        stalled: bool = False,
    ) -> JournalBatch:
        return JournalBatch(
            events=events,
            attached=attached,
            lost=lost,
            corrupt=self._corrupt,
            in_flight=self._in_flight,
            stalled=stalled,
        )

    def _open(self) -> mmap.mmap | None:
        if self._map is not None:
            return self._map
        try:
            with self._path.open("rb") as fh:
                file_size = os.fstat(fh.fileno()).st_size
                if file_size < HEADER_SIZE:
                    self._corrupt = f"journal file is too small ({file_size} bytes)"
                    return None
                view = mmap.mmap(fh.fileno(), file_size, access=mmap.ACCESS_READ)
        except OSError as exc:
            self._corrupt = f"journal file unreadable: {exc.strerror or exc}"
            return None
        magic, version, record_size, capacity, _, _, _, order, _, _ = _HEADER.unpack_from(view, 0)
        problem = None
        if magic != MAGIC or version != VERSION or order != BYTE_ORDER_MARK:
            problem = "journal header has a bad magic, version or byte order"
        elif record_size != RECORD_SIZE:
            problem = f"journal record size {record_size} != {RECORD_SIZE}"
        elif HEADER_SIZE + capacity * RECORD_SIZE > file_size:
            problem = f"journal capacity {capacity} exceeds the file size"
        if problem is not None:
            view.close()
            self._corrupt = problem
            return None
        self._capacity = capacity
        self._map = view
        return view
