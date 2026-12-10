"""Backend client for the in-GDB extension's ``-tracelab-*`` MI commands.

Each command sends one JSON object (as an MI c-string) and receives the extension's JSON
reply, decoded by the transport's fast path. Replies are validated into frozen
dataclasses here, so a malformed reply is a :class:`GdbProcessError`, never a silent
default.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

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
        text_reply = result.payload.get("json")
        if not isinstance(text_reply, str):
            raise GdbProcessError(f"{command} returned no JSON reply")
        try:
            return json.loads(text_reply)
        except ValueError as exc:
            raise GdbProcessError(f"{command} returned malformed JSON: {exc}") from exc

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
