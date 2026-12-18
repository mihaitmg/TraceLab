"""Allocator journal ABI (v3), shared with ``sandbox/shim/alloc_journal.h``.

The trace binary is linked with a shim that appends one fixed-size record per
allocator call made from the user's code into a ``MAP_SHARED`` file the backend
presized. At each GDB stop (all threads halted) the backend reads the records
committed since the previous stop with ``pread`` on a descriptor it opened before
the program ran: no GDB round trip. The traced program can open, shrink or replace
the file (its path is in the program's environment), so the reader never maps it
(a mapping read past a shrunk end raises SIGBUS in the server) and never reopens it
by path (a FIFO put there would block). The module is pure: no GDB, sandbox or
subprocess dependency.

Header (64 bytes, little-endian)::

    0 magic[8]  8 version:u32  12 record_size:u32  16 capacity:u64
    24 reserved:u64 (next slot, shim)  32 lost:u32 (shim)  36 attached:u32 (shim)
    40 byte_order:u32  44 pointer_size:u32 (shim)
    48 inflight:u32 (shim: wrapper calls between entry and return)
    52 laps:u32 (GDB extension: full laps spilled out of the file)
    56 tcache_key:u64 (shim: glibc's tcache key, written once at attach; 0 = unknown)

Record (40 bytes)::

    0 commit:u32 (slot + 1, stored last)  4 kind:u8  5 flags:u8  6 pad:u16
    8 result:u64  16 arg:u64  24 size:u64  32 caller:u64

Laps (v2): once the journal is three quarters full, the shim calls a hook on which the
GDB extension keeps a breakpoint that never stops the program. When every reserved
record is committed, the extension copies the records out, clears them and
``reserved`` and increments ``laps``, all with the program's threads halted. The reader
fetches the spilled laps from the extension (:data:`SpillSource`), skips the records of
the first one it already read, and validates every record exactly as a live one.
Nothing is overwritten unread: without a debugger, or past the extension's spill cap,
the journal fills up and the shim sets ``LOST_OVERFLOW`` as in v1.

Tcache key (v3): at attach the shim frees one chunk of its own and stores the word glibc
wrote into its second word, the random key every tcache entry of the process carries
(see :mod:`tracelab.heap.tcache`).
"""

from __future__ import annotations

import os
import stat
import struct
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import IntEnum, IntFlag
from pathlib import Path
from types import TracebackType

MAGIC = b"TLJRNL1\0"
VERSION = 3
HEADER_SIZE = 64
RECORD_SIZE = 40
BYTE_ORDER_MARK = 0x01020304

_HEADER = struct.Struct("<8sIIQQIIIIIIQ")
_RECORD = struct.Struct("<IBBHQQQQ")
_FLAG_FAILED = 0x1
LAPS_OFFSET = 52

SpillSource = Callable[[int], Sequence[bytes]]
"""``from_lap -> raw records of every spilled lap from that index on``, one per lap.
Raises :class:`SpillError` when the laps cannot be had (the journal is then corrupt)."""


class SpillError(Exception):
    """The debugger could not spill or hand back journal laps."""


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
    laps: int = 0
    """Full laps the debugger spilled out of the file so far."""
    tcache_key: int | None = None
    """The key glibc writes into every chunk on a tcache bin, ``None`` when unknown."""


def create_journal(path: Path, capacity: int) -> None:
    """Create ``path`` presized for ``capacity`` records, header written.

    The inferior never extends the file, so ``RLIMIT_FSIZE`` cannot trigger.
    """
    if capacity <= 0:
        raise ValueError(f"journal capacity must be positive, got {capacity}")
    header = _HEADER.pack(
        MAGIC, VERSION, RECORD_SIZE, capacity, 0, 0, 0, BYTE_ORDER_MARK, 0, 0, 0, 0
    )
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.ftruncate(fd, HEADER_SIZE + RECORD_SIZE * capacity)
        os.pwrite(fd, header, 0)
    finally:
        os.close(fd)


class JournalReader:
    """Incremental reader over a journal file.

    Entering the reader opens the file once (``O_NOFOLLOW | O_NONBLOCK``, a regular file
    only); enter it before the traced program starts. Every later read is a bounded
    ``pread`` on that descriptor, and a short read marks the journal corrupt. ``spill``
    fetches the laps the debugger spilled out of the file (see the module docstring).
    """

    def __init__(self, path: Path, *, spill: SpillSource | None = None) -> None:
        self._path = path
        self._spill = spill
        self._laps = 0
        self._fd: int | None = None
        self._capacity = 0
        self._next = 0
        self._last_reserved = 0
        self._corrupt: str | None = None
        self._in_flight = False
        self._tcache_key: int | None = None

    def __enter__(self) -> JournalReader:
        self._open()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None

    def read_new(self) -> JournalBatch:
        """Return the records committed since the previous call, in slot order."""
        if self._corrupt is not None:
            return self._batch((), False, LostFlag(0))
        header = self._read(0, HEADER_SIZE)
        if header is None:
            return self._batch((), False, LostFlag(0))
        _, _, _, _, reserved, lost_bits, attached, _, _, inflight, laps, key = _HEADER.unpack(
            header
        )
        self._in_flight = inflight != 0
        lost = LostFlag(lost_bits & 0xF)
        if self._tcache_key is None:
            if attached and key:  # the shim writes it once, while attaching
                self._tcache_key = key
        elif key != self._tcache_key:
            self._corrupt = (
                f"journal tcache key changed after it was learned "
                f"({self._tcache_key:#x} -> {key:#x})"
            )
            return self._batch((), bool(attached), lost)
        events: list[JournalEvent] = []
        if laps != self._laps:
            spilled = self._read_laps(laps)
            if spilled is None:
                return self._batch((), bool(attached), lost)
            events = spilled
        if reserved < self._last_reserved:
            self._corrupt = (
                f"journal slot counter went backwards ({self._last_reserved} -> {reserved})"
            )
            return self._batch((), bool(attached), lost)
        self._last_reserved = reserved
        if reserved > self._capacity:
            lost |= LostFlag.OVERFLOW
        end = min(reserved, self._capacity)
        first = self._next
        chunk = self._read(HEADER_SIZE + first * RECORD_SIZE, (end - first) * RECORD_SIZE)
        if chunk is None:
            return self._batch((), bool(attached), lost)
        while self._next < end:
            offset = (self._next - first) * RECORD_SIZE
            record = _RECORD.unpack_from(chunk, offset)
            commit, kind = record[0], record[1]
            if commit != self._next + 1:
                break  # A thread halted mid-write: read it at the next stop.
            if kind not in _KNOWN_KINDS:
                self._corrupt = f"journal record {self._next} has unknown kind {kind}"
                break
            events.append(_event(record))
            self._next += 1
        return self._batch(tuple(events), bool(attached), lost, stalled=self._next < end)

    def _read_laps(self, laps: int) -> list[JournalEvent] | None:
        """The events of the laps spilled since the last read; ``None`` (and ``_corrupt``
        set) when they cannot be trusted.

        The first lap fetched is the one the reader was in: its first ``_next`` records
        were read live before the spill. Spilled laps are complete, so every record must
        be committed; reading then restarts at slot 0 of the live region.
        """
        if laps < self._laps:
            self._corrupt = f"journal lap counter went backwards ({self._laps} -> {laps})"
            return None
        if self._spill is None:
            self._corrupt = "the journal spilled a lap but no spill source is set"
            return None
        try:
            fetched = self._spill(self._laps)
        except SpillError as exc:
            self._corrupt = str(exc)
            return None
        if len(fetched) != laps - self._laps:
            self._corrupt = (
                f"journal header counts {laps} laps, the debugger spilled "
                f"{self._laps + len(fetched)}"
            )
            return None
        events: list[JournalEvent] = []
        for index, data in enumerate(fetched):
            lap = self._laps + index
            if len(data) % RECORD_SIZE:
                self._corrupt = f"spilled journal lap {lap} is not whole records"
                return None
            start = self._next if index == 0 else 0
            for slot in range(start, len(data) // RECORD_SIZE):
                record = _RECORD.unpack_from(data, slot * RECORD_SIZE)
                commit, kind = record[0], record[1]
                if commit != slot + 1:
                    self._corrupt = f"spilled journal lap {lap} record {slot} is not committed"
                    return None
                if kind not in _KNOWN_KINDS:
                    self._corrupt = (
                        f"spilled journal lap {lap} record {slot} has unknown kind {kind}"
                    )
                    return None
                events.append(_event(record))
        self._laps = laps
        self._next = 0
        self._last_reserved = 0
        return events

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
            laps=self._laps,
            tcache_key=self._tcache_key,
        )

    def _read(self, offset: int, length: int) -> bytes | None:
        """``length`` bytes at ``offset``, or ``None`` (journal marked corrupt)."""
        if self._fd is None:
            self._corrupt = self._corrupt or "journal file was never opened"
            return None
        if length == 0:
            return b""
        try:
            data = os.pread(self._fd, length, offset)
        except OSError as exc:
            self._corrupt = f"journal file unreadable: {exc.strerror or exc}"
            return None
        if len(data) != length:
            self._corrupt = f"journal file shrank below {offset + length} bytes"
            return None
        return data

    def _open(self) -> None:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
        try:
            fd = os.open(self._path, flags)
        except OSError as exc:
            self._corrupt = f"journal file unreadable: {exc.strerror or exc}"
            return
        try:
            info = os.fstat(fd)
        except OSError as exc:
            os.close(fd)
            self._corrupt = f"journal file unreadable: {exc.strerror or exc}"
            return
        if not stat.S_ISREG(info.st_mode):
            os.close(fd)
            self._corrupt = "journal is not a regular file"
            return
        self._fd = fd
        header = self._read(0, HEADER_SIZE)
        if header is None:
            return
        magic, version, record_size, capacity, _, _, _, order, *_ = _HEADER.unpack(header)
        if magic != MAGIC or order != BYTE_ORDER_MARK:
            self._corrupt = "journal header has a bad magic or byte order"
        elif version != VERSION:
            self._corrupt = f"unsupported journal version {version}"
        elif record_size != RECORD_SIZE:
            self._corrupt = f"journal record size {record_size} != {RECORD_SIZE}"
        elif HEADER_SIZE + capacity * RECORD_SIZE > info.st_size:
            self._corrupt = f"journal capacity {capacity} exceeds the file size"
        else:
            self._capacity = capacity


def _event(record: tuple[int, ...]) -> JournalEvent:
    """A validated record: ``(commit, kind, flags, pad, result, arg, size, caller)``."""
    _, kind, flags, _, result, arg, size, caller = record
    return JournalEvent(
        kind=EventKind(kind),
        failed=bool(flags & _FLAG_FAILED),
        result=result,
        arg=arg,
        size=size,
        caller=caller,
    )
