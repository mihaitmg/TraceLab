"""Backend client for the in-GDB extension's ``-tracelab-*`` MI commands.

Each command sends one JSON object (as an MI c-string) and receives the extension's JSON
reply, decoded by the transport's fast path. Replies are validated into frozen
dataclasses here, so a malformed reply is a :class:`GdbProcessError`, never a silent
default.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, cast, get_args

from tracelab.gdb.errors import GdbProcessError
from tracelab.gdb.mi_transport import mi_quote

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


FieldKind = Literal["pointer", "int", "float", "char_array", "array", "struct", "union", "other"]
_FIELD_KINDS: frozenset[str] = frozenset(get_args(FieldKind))


@dataclass(frozen=True, slots=True)
class CrawlRoot:
    address: int
    struct_type: str
    """A type name ``gdb.lookup_type`` resolves (``struct Node``, a typedef name)."""
    owner: str


@dataclass(frozen=True, slots=True)
class RawField:
    name: str
    kind: FieldKind
    text: str
    """GDB's formatting of the member, exactly as a whole-struct print shows it."""
    target: int | None
    """The pointer value of a ``pointer`` field."""
    target_type: str | None
    """The pointee type name when it is a struct or union (the crawl follows these)."""


@dataclass(frozen=True, slots=True)
class RawBlock:
    address: int
    struct_type: str
    owner: str
    readable: bool
    fields: tuple[RawField, ...]


@dataclass(frozen=True, slots=True)
class CrawlReply:
    blocks: tuple[RawBlock, ...]
    truncated: bool


def _field[T](payload: dict[str, Any], key: str, kind: type[T]) -> T:
    value = payload.get(key)
    if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
        raise GdbProcessError(f"GDB Python extension reply has a malformed {key!r}")
    return value


class GdbExtension:
    def __init__(self, session: GdbSession) -> None:
        self._session = session

    def call(self, command: str, arguments: object | None = None) -> Any:
        """Run one extension command and return its decoded JSON reply."""
        text = command if arguments is None else f"{command} {mi_quote(json.dumps(arguments))}"
        result = self._session.command(text)
        if not result.ok:
            raise GdbProcessError(f"{command} failed: {result.error_message}")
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
        """Every frame of ``source_name``, leaf first, with its variables read live."""
        reply = self.call("-tracelab-frames", {"source": source_name, "max_frames": max_frames})
        raw_frames = reply.get("frames") if isinstance(reply, dict) else None
        if not isinstance(raw_frames, list):
            raise GdbProcessError("-tracelab-frames reply has no frame list")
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
                "roots": [[root.address, root.struct_type, root.owner] for root in roots],
                "skip": sorted(skip),
                "max_nodes": max_nodes,
                "low_guard": low_guard,
            },
        )
        if not isinstance(reply, dict):
            raise GdbProcessError("-tracelab-crawl reply is not an object")
        raw_blocks = _field(reply, "blocks", list)
        return CrawlReply(
            blocks=tuple(_block(entry) for entry in raw_blocks),
            truncated=_field(reply, "truncated", bool),
        )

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


def _block(entry: object) -> RawBlock:
    if not isinstance(entry, dict):
        raise GdbProcessError("-tracelab-crawl has a malformed block")
    return RawBlock(
        address=_field(entry, "address", int),
        struct_type=_field(entry, "struct_type", str),
        owner=_field(entry, "owner", str),
        readable=_field(entry, "readable", bool),
        fields=tuple(_raw_field(item) for item in _field(entry, "fields", list)),
    )


def _raw_field(entry: object) -> RawField:
    if not isinstance(entry, dict):
        raise GdbProcessError("-tracelab-crawl has a malformed field")
    kind = _field(entry, "kind", str)
    target = entry.get("target")
    target_type = entry.get("target_type")
    if (
        kind not in _FIELD_KINDS
        or (target is not None and (not isinstance(target, int) or isinstance(target, bool)))
        or (target_type is not None and not isinstance(target_type, str))
    ):
        raise GdbProcessError("-tracelab-crawl has a malformed field")
    return RawField(
        name=_field(entry, "name", str),
        kind=cast(FieldKind, kind),
        text=_field(entry, "text", str),
        target=target,
        target_type=target_type,
    )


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
