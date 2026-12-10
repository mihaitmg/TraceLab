"""Map return addresses in the traced program to source lines.

The allocator journal records each wrapper's return address. The call that made the
allocation is the line-table entry with the greatest ``pc <= address - 1`` (the return
address itself may already belong to the next line). The table comes from one
``-symbol-list-lines <file>`` per session; GDB marks the end of each address range with
``line="0"``, so an address past the user's text (libc running a callback) maps to no
line.
"""

from __future__ import annotations

import bisect
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from tracelab.gdb.session import GdbSession

ADDRESS_MASK = (1 << 48) - 1
"""User-space text addresses fit in 48 bits on amd64 and arm64; higher bits of a return
address can be an arm64 pointer-authentication code."""


def _int(raw: object) -> int | None:
    try:
        return int(str(raw), 0)
    except ValueError:
        return None


class LineTable:
    def __init__(self, entries: list[tuple[int, int]]) -> None:
        entries.sort()
        self._pcs = [pc for pc, _ in entries]
        self._lines = [line for _, line in entries]

    @classmethod
    def parse(cls, payload: Mapping[str, Any]) -> LineTable:
        """Parse MI ``lines=[{pc="0x401136",line="5"},…]`` (one source file's entries)."""
        entries: dict[int, int] = {}
        raw = payload.get("lines")
        for item in raw if isinstance(raw, list) else []:
            if not isinstance(item, dict):
                continue
            pc = _int(item.get("pc", ""))
            line = _int(item.get("line", ""))
            if pc is None or line is None or line < 0:
                continue
            # Several entries can share a pc (an end marker and the next sequence's
            # start): the real line wins over the end marker.
            if line or pc not in entries:
                entries[pc] = line
        return cls(list(entries.items()))

    def line_for_return_address(self, address: int) -> int | None:
        """The source line of the call that returns to ``address`` (``None``: unknown)."""
        target = (address & ADDRESS_MASK) - 1
        index = bisect.bisect_right(self._pcs, target) - 1
        if index < 0:
            return None
        line = self._lines[index]
        return line or None


def load_line_table(session: GdbSession, source_name: str) -> LineTable:
    """One ``-symbol-list-lines`` round trip; an empty table when GDB refuses it."""
    result = session.command(f"-symbol-list-lines {source_name}")
    if not result.ok:
        return LineTable([])
    return LineTable.parse(result.payload)
