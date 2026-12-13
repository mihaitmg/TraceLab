"""A generic reader for the Callgrind profile format (Callgrind, xtree reports).

Supported: the ``events:``, ``positions:``, ``totals:``, ``summary:`` and ``desc:``
headers;
``fl=`` / ``fi=`` / ``fe=`` / ``fn=`` / ``cfi=`` / ``cfl=`` / ``cfn=`` with ``(id) name``
compression and bare ``(id)`` references; ``calls=<count> <target>`` followed by the
one cost line it binds (the count is kept); relative positions (``+n``, ``-n``, ``*``); and missing
trailing costs (zero). Only the ``line`` position column is kept; object specs
(``ob=`` / ``cob=``) are ignored.

Blank lines never reset context, and a malformed line is skipped, so a report cut off
at any byte keeps every record before the cut.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_NAME_RE = re.compile(r"^\((\d+)\)(?:\s+(.*))?$")
_SPEC_RE = re.compile(r"^(fl|fi|fe|fn|cfi|cfl|cfn|calls)=(.*)$")
_HEADER_RE = re.compile(r"^([a-z]+):\s*(.*)$")


@dataclass(frozen=True, slots=True)
class CostLine:
    """Costs a function spent itself on one line."""

    file: str
    function: str
    line: int
    costs: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class CallCost:
    """Inclusive costs of a call made from one line to ``callee``."""

    file: str
    function: str
    line: int
    callee_file: str
    callee: str
    costs: tuple[int, ...]
    count: int = 0
    """How many times the call was made (``calls=<count>``)."""


@dataclass(frozen=True, slots=True)
class CallgrindProfile:
    events: tuple[str, ...]
    totals: tuple[int, ...] | None
    self_costs: tuple[CostLine, ...]
    calls: tuple[CallCost, ...]
    descs: tuple[str, ...] = ()
    """Raw ``desc:`` header values, in file order."""
    ended: bool = False
    """The trailing ``totals:`` line was read (``summary:`` heads the file, so a dump cut
    anywhere in its body still has ``totals`` from it but is not ``ended``)."""


def _number(raw: str) -> int | None:
    text = raw.replace(",", "")
    try:
        return int(text, 16) if text[:2].lower() == "0x" else int(text)
    except ValueError:
        return None


@dataclass(slots=True)
class _Reader:
    events: tuple[str, ...] = ()
    totals: tuple[int, ...] | None = None
    ended: bool = False
    positions: tuple[str, ...] = ("line",)
    files: dict[str, str] = field(default_factory=dict)
    functions: dict[str, str] = field(default_factory=dict)
    file: str = ""
    """The current function's file (``fl=``)."""
    inline_file: str | None = None
    """The file cost lines belong to after ``fi=`` / ``fe=``, until the next ``fl=``."""
    function: str = ""
    callee_file: str | None = None
    callee: str = ""
    pending_call: int | None = None
    """The count of the ``calls=`` line awaiting its cost line."""
    last_line: int = 0
    self_costs: list[CostLine] = field(default_factory=list)
    calls: list[CallCost] = field(default_factory=list)
    descs: list[str] = field(default_factory=list)

    def feed(self, raw: str) -> None:
        line = raw.strip()
        if not line or line.startswith("#"):
            return
        spec = _SPEC_RE.match(line)
        if spec is not None:
            self._spec(spec.group(1), spec.group(2).strip())
            return
        if line[0].isdigit() or line[0] in "+-*":
            self._cost(line.split())
            return
        if line.startswith("desc:"):
            self.descs.append(line.split(":", 1)[1].strip())
            return
        header = _HEADER_RE.match(line)
        if header is not None:
            self._header(header.group(1), header.group(2).split())

    def _name(self, table: dict[str, str], value: str) -> str | None:
        match = _NAME_RE.match(value)
        if match is None:
            return value or None
        ident, name = match.group(1), match.group(2)
        if name:
            table[ident] = name.strip()
            return table[ident]
        return table.get(ident)

    def _spec(self, key: str, value: str) -> None:
        if key == "calls":
            count = value.split(maxsplit=1)
            self.pending_call = _number(count[0]) if count else None
            return
        table = self.functions if key in ("fn", "cfn") else self.files
        name = self._name(table, value)
        if name is None:
            return
        if key == "fl":
            self.file, self.inline_file, self.callee_file = name, None, None
        elif key in ("fi", "fe"):
            self.inline_file = None if name == self.file else name
        elif key == "fn":
            self.function, self.callee_file = name, None
        elif key in ("cfi", "cfl"):
            self.callee_file = name
        else:
            self.callee = name

    def _header(self, key: str, values: list[str]) -> None:
        if key == "events":
            self.events = tuple(values)
        elif key == "positions":
            self.positions = tuple(values) or ("line",)
        elif key in ("totals", "summary"):
            numbers = [_number(v) for v in values]
            if numbers and all(n is not None for n in numbers):
                self.totals = tuple(n for n in numbers if n is not None)
                self.ended = self.ended or key == "totals"

    def _position(self, raw: str) -> int | None:
        if raw == "*":
            return self.last_line
        if raw[0] in "+-":
            delta = _number(raw[1:])
            if delta is None:
                return None
            return self.last_line + (delta if raw[0] == "+" else -delta)
        return _number(raw)

    def _drop_call(self) -> None:
        """Forget a pending call whose cost line was malformed, with its ``cfi=``."""
        if self.pending_call is not None:
            self.pending_call, self.callee_file = None, None

    def _cost(self, parts: list[str]) -> None:
        width = len(self.positions)
        if len(parts) < width:
            self._drop_call()
            return
        line_col = self.positions.index("line") if "line" in self.positions else None
        line = self.last_line
        if line_col is not None:
            position = self._position(parts[line_col])
            if position is None:
                self._drop_call()
                return
            line = position
        numbers = [_number(v) for v in parts[width:]]
        if any(n is None for n in numbers) or len(numbers) > max(len(self.events), 1):
            self._drop_call()
            return
        costs = tuple(n for n in numbers if n is not None)
        costs += (0,) * (len(self.events) - len(costs))
        self.last_line = line
        file = self.inline_file or self.file
        if self.pending_call is not None:
            callee_file = self.callee_file if self.callee_file is not None else self.file
            self.calls.append(
                CallCost(
                    file, self.function, line, callee_file, self.callee, costs, self.pending_call
                )
            )
            self.pending_call, self.callee_file = None, None
        else:
            self.self_costs.append(CostLine(file, self.function, line, costs))


def parse_callgrind(text: str) -> CallgrindProfile:
    """Read a Callgrind-format profile; anything malformed is skipped."""
    reader = _Reader()
    for raw in text.splitlines():
        reader.feed(raw)
    return CallgrindProfile(
        events=reader.events,
        totals=reader.totals,
        self_costs=tuple(reader.self_costs),
        calls=tuple(reader.calls),
        descs=tuple(reader.descs),
        ended=reader.ended,
    )
