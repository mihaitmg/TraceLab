"""Backend client for the in-GDB extension's ``-tracelab-*`` MI commands.

Each command sends one JSON object (as an MI c-string) and receives the extension's JSON
reply, decoded by the transport's fast path. Replies are validated into frozen
dataclasses here, so a malformed reply is a :class:`GdbProcessError`, never a silent
default.
"""

from __future__ import annotations

import base64
import binascii
import json
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from tracelab.gdb.errors import GdbProcessError
from tracelab.gdb.mi_transport import mi_quote
from tracelab.gdb.mi_values import member_keys
from tracelab.heap.journal import HEADER_SIZE, MAGIC, RECORD_SIZE, VERSION, LostFlag

if TYPE_CHECKING:
    from tracelab.gdb.session import GdbSession


@dataclass(frozen=True, slots=True)
class ExtensionInfo:
    protocol: int
    gdb_version: str
    python_version: str
    pointer_size: int
    little_endian: bool


@dataclass(frozen=True, slots=True)
class RawVar:
    """One argument or local as ``-stack-list-variables --simple-values`` reports it."""

    name: str
    type: str
    value: str | None
    """``None`` for arrays, structs and unions."""
    is_argument: bool
    decl_line: int


@dataclass(frozen=True, slots=True)
class RawFrame:
    level: int
    """GDB's frame number (0 = newest), counting foreign frames too."""
    func: str
    file: str
    fullname: str
    line: int
    variables: tuple[RawVar, ...]


@dataclass(frozen=True, slots=True)
class CrawlRoot:
    address: int
    struct_type: str
    """A type name ``gdb.lookup_type`` resolves (``struct Node``, a typedef name)."""


@dataclass(frozen=True, slots=True)
class RawBlock:
    address: int
    struct_type: str
    fields: dict[str, str] | None
    """``{member: text}``, each text as a whole-struct print shows the member; ``None``
    when the type is unknown or the memory cannot be read."""


@dataclass(frozen=True, slots=True)
class CrawlReply:
    blocks: tuple[RawBlock, ...]
    """Blocks past ``max_nodes`` are not read: the backend asks again for what it misses."""


SPILL_PAGE_BYTES = 4 * 1024 * 1024
"""Raw record bytes per ``-tracelab-journal-spill`` reply (at least one lap). A reply is
encoded, sent and parsed under the per-command timeout, so a page is bounded in bytes:
a fixed lap count would grow with the journal capacity (8 default laps are 20 MiB)."""


def spill_page_laps(capacity: int) -> int:
    """Laps per spill reply for a journal of ``capacity`` records per lap."""
    return max(1, SPILL_PAGE_BYTES // (capacity * RECORD_SIZE))


@dataclass(frozen=True, slots=True)
class JournalSpill:
    laps: tuple[bytes, ...]
    """Raw records of every lap from the requested index on, one entry per lap."""
    error: str | None
    """Why spilling stopped (a forged header, a failed read); the journal is unusable."""


def journal_layout(capacity: int, max_records: int) -> dict[str, object]:
    """The journal ABI the extension needs to spill laps, from :mod:`tracelab.heap.journal`."""
    return {
        "magic": base64.b64encode(MAGIC).decode("ascii"),
        "version": VERSION,
        "header_size": HEADER_SIZE,
        "record_size": RECORD_SIZE,
        "capacity": capacity,
        "max_records": max_records,
        "overflow_bit": int(LostFlag.OVERFLOW),
    }


class ExtensionCommandError(GdbProcessError):
    """The extension answered ``^error``: GDB rejected this one command (no frame, a
    malformed argument). The channel itself is still healthy."""


def _field[T](payload: dict[str, Any], key: str, kind: type[T]) -> T:
    value = payload.get(key)
    if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
        raise GdbProcessError(f"GDB Python extension reply has a malformed {key!r}")
    return value


class GdbExtension:
    def __init__(self, session: GdbSession) -> None:
        self._session = session
        self._spill_page_laps = 1

    def call(self, command: str, arguments: object | None = None) -> Any:
        """Run one extension command and return its decoded JSON reply."""
        text = command if arguments is None else f"{command} {mi_quote(json.dumps(arguments))}"
        result = self._session.command(text)
        if not result.ok:
            raise ExtensionCommandError(f"{command} failed: {result.error_message}")
        if result.json is None:
            raise GdbProcessError(f"{command} returned no JSON reply")
        return result.json

    def hello(self) -> ExtensionInfo:
        reply = self.call("-tracelab-hello")
        if not isinstance(reply, dict):
            raise GdbProcessError("GDB Python extension handshake is not an object")
        return ExtensionInfo(
            protocol=_field(reply, "protocol", int),
            gdb_version=_field(reply, "gdb_version", str),
            python_version=_field(reply, "python_version", str),
            pointer_size=_field(reply, "pointer_size", int),
            little_endian=_field(reply, "little_endian", bool),
        )

    def frames(self, source_name: str, max_frames: int) -> tuple[RawFrame, ...]:
        """Every frame of ``source_name``, leaf first, with its variables read live.

        A stack deeper than ``max_frames`` is an error: without its outer frames every
        depth the trace reports would be wrong.
        """
        reply = self.call("-tracelab-frames", {"source": source_name, "max_frames": max_frames})
        if not isinstance(reply, dict):
            raise GdbProcessError("-tracelab-frames reply is not an object")
        raw_frames = _field(reply, "frames", list)
        if _field(reply, "truncated", bool):
            raise GdbProcessError(f"the call stack is deeper than {max_frames} frames")
        return tuple(_frame(entry) for entry in raw_frames)

    def crawl(
        self,
        roots: Sequence[CrawlRoot],
        *,
        skip: Collection[int],
        max_nodes: int,
        low_guard: int,
    ) -> CrawlReply:
        """The struct closure of ``roots``, breadth first, read inside GDB in one call."""
        reply = self.call(
            "-tracelab-crawl",
            {
                "roots": [[root.address, root.struct_type] for root in roots],
                "skip": sorted(skip),
                "max_nodes": max_nodes,
                "low_guard": low_guard,
            },
        )
        if not isinstance(reply, dict):
            raise GdbProcessError("-tracelab-crawl reply is not an object")
        layouts = _layouts(_field(reply, "layouts", dict))
        return CrawlReply(
            blocks=tuple(_block(entry, layouts) for entry in _field(reply, "blocks", list)),
        )

    def journal_arm(self, capacity: int, max_records: int) -> bool:
        """Spill full journal laps from now on; ``False`` when the binary has no hook."""
        reply = self.call("-tracelab-journal-arm", journal_layout(capacity, max_records))
        if not isinstance(reply, dict):
            raise GdbProcessError("-tracelab-journal-arm reply is not an object")
        self._spill_page_laps = spill_page_laps(capacity)
        return _field(reply, "armed", bool)

    def journal_spill(self, from_lap: int) -> JournalSpill:
        """Every lap spilled from ``from_lap`` on, fetched in pages; older laps are freed."""
        laps: list[bytes] = []
        while True:
            reply = self.call(
                "-tracelab-journal-spill",
                {"from_lap": from_lap + len(laps), "max_laps": self._spill_page_laps},
            )
            if not isinstance(reply, dict):
                raise GdbProcessError("-tracelab-journal-spill reply is not an object")
            total = _field(reply, "laps", int)
            error = reply.get("error")
            if error is not None and not isinstance(error, str):
                raise GdbProcessError("-tracelab-journal-spill has a malformed error")
            page = _field(reply, "records", list)
            try:
                laps.extend(base64.b64decode(item, validate=True) for item in page)
            except (TypeError, binascii.Error) as exc:
                raise GdbProcessError("-tracelab-journal-spill has malformed records") from exc
            if from_lap + len(laps) >= total or not page:
                # Past the spill cap the journal header carries LOST_OVERFLOW itself.
                return JournalSpill(tuple(laps), error)

    def symbols(self) -> tuple[str, dict[str, tuple[int, bool]]]:
        """Frame 0's function and ``{local: (decl_line, is_argument)}``, innermost first."""
        reply = self.call("-tracelab-symbols")
        if not isinstance(reply, dict):
            raise GdbProcessError("-tracelab-symbols reply is not an object")
        function = _field(reply, "function", str)
        raw = _field(reply, "symbols", dict)
        symbols: dict[str, tuple[int, bool]] = {}
        for name, pair in raw.items():
            if (
                not isinstance(pair, list)
                or len(pair) != 2
                or not isinstance(pair[0], int)
                or not isinstance(pair[1], bool)
            ):
                raise GdbProcessError(f"-tracelab-symbols has a malformed entry for {name!r}")
            symbols[str(name)] = (pair[0], pair[1])
        return function, symbols


def _layouts(raw: dict[str, Any]) -> dict[str, list[str]]:
    for names in raw.values():
        if type(names) is not list or not all(type(name) is str for name in names):
            raise GdbProcessError("-tracelab-crawl has a malformed layout")
    return raw


def _block(entry: object, layouts: dict[str, list[str]]) -> RawBlock:
    """``[address, type, texts | null]``, ``texts`` aligned with the type's layout."""
    if type(entry) is not list or len(entry) != 3:
        raise GdbProcessError("-tracelab-crawl has a malformed block")
    address, struct_type, texts = entry
    if type(address) is not int or type(struct_type) is not str:
        raise GdbProcessError("-tracelab-crawl has a malformed block")
    if texts is None:
        return RawBlock(address, struct_type, None)
    names = layouts.get(struct_type)
    if (
        names is None
        or type(texts) is not list
        or len(texts) != len(names)
        or not all(type(text) is str for text in texts)
    ):
        raise GdbProcessError(f"-tracelab-crawl has a malformed block at {address:#x}")
    return RawBlock(address, struct_type, dict(zip(member_keys(names), texts, strict=True)))


def _frame(entry: object) -> RawFrame:
    if not isinstance(entry, dict):
        raise GdbProcessError("-tracelab-frames has a malformed frame")
    raw_vars = _field(entry, "variables", list)
    return RawFrame(
        level=_field(entry, "level", int),
        func=_field(entry, "func", str),
        file=_field(entry, "file", str),
        fullname=_field(entry, "fullname", str),
        line=_field(entry, "line", int),
        variables=tuple(_var(item) for item in raw_vars),
    )


def _var(entry: object) -> RawVar:
    if not isinstance(entry, dict):
        raise GdbProcessError("-tracelab-frames has a malformed variable")
    value = entry.get("value")
    if value is not None and not isinstance(value, str):
        raise GdbProcessError("-tracelab-frames has a malformed variable value")
    return RawVar(
        name=_field(entry, "name", str),
        type=_field(entry, "type", str),
        value=value,
        is_argument=_field(entry, "is_argument", bool),
        decl_line=_field(entry, "decl_line", int),
    )
