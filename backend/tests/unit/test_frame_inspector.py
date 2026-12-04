"""Caller frames from the depth cache, refreshed by address without leaving frame 0."""

from __future__ import annotations

import re
from typing import Any, cast

from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.scope_filter import ScopeFilter
from tracelab.gdb.frames import FrameInspector
from tracelab.gdb.mi_transport import MiResult
from tracelab.gdb.session import GdbSession, StopLocation

SOURCE = """\
void swap(int *a, int *b) {
    int t = *a;
    *a = *b;
    *b = t;
}
int main(void) {
    int x = 1;
    int y = 2;
    int steps = 0;
    swap(&x, &y);
    steps++;
    return x;
}
"""

_EVAL_RE = re.compile(r'^-data-evaluate-expression "(.*)"$')


class FakeSession:
    """Answers the MI commands :class:`FrameInspector` sends, from scripted state."""

    def __init__(self) -> None:
        self.stack: list[dict[str, str]] = []
        self.variables: list[dict[str, str]] = []
        self.addresses: dict[str, str] = {}
        self.memory: dict[str, str] = {}
        self.sent: list[str] = []

    def commands(self, cmds: list[str]) -> list[MiResult]:
        return [self._answer(cmd) for cmd in cmds]

    def _answer(self, cmd: str) -> MiResult:
        self.sent.append(cmd)
        if cmd == "-stack-list-frames":
            return MiResult(0, "done", {"stack": [{"frame": f} for f in self.stack]})
        if cmd.startswith("-stack-list-variables"):
            return MiResult(0, "done", {"variables": self.variables})
        match = _EVAL_RE.match(cmd)
        assert match, cmd
        expr = match.group(1)
        if expr.startswith("&") and expr[1:] in self.addresses:
            return MiResult(0, "done", {"value": f"(int *) {self.addresses[expr[1:]]}"})
        read = re.fullmatch(r"\*\(int \*\)\((0x[0-9a-f]+)\)", expr)
        if read and read.group(1) in self.memory:
            return MiResult(0, "done", {"value": self.memory[read.group(1)]})
        return MiResult(0, "error", {"msg": f"No symbol in current context: {expr}"})


def _evaluated(session: FakeSession) -> list[str]:
    return [m.group(1) for cmd in session.sent if (m := _EVAL_RE.match(cmd))]


def _at(func: str, line: int) -> StopLocation:
    return StopLocation(func=func, file="main.c", fullname="/w/main.c", line=line)


def _variable(name: str, value: str, vtype: str = "int") -> dict[str, Any]:
    return {"name": name, "type": vtype, "value": value}


def test_address_taken_caller_locals_are_reread_through_their_address() -> None:
    source = CSourceIndex(SOURCE)
    session = FakeSession()
    inspector = FrameInspector(cast(GdbSession, session), source, ScopeFilter(source), "main.c")

    # main is the leaf on the call line: ``&x`` and ``&y`` are captured once.
    session.stack = [{"func": "main", "file": "main.c", "line": "10"}]
    session.variables = [_variable("x", "1"), _variable("y", "2"), _variable("steps", "0")]
    session.addresses = {"x": "0x7ffe0010", "y": "0x7ffe0014"}
    first = inspector.collect(_at("main", 10))
    assert first.callers == ()
    assert sorted(_evaluated(session)) == ["&x", "&y"]

    # Inside swap, after ``*a = *b``: main's x changed through the pointer.
    session.sent.clear()
    session.stack = [
        {"func": "swap", "file": "main.c", "line": "4"},
        {"func": "main", "file": "main.c", "line": "10"},
    ]
    session.variables = [
        _variable("a", "0x7ffe0010", "int *"),
        _variable("b", "0x7ffe0014", "int *"),
        _variable("t", "1"),
    ]
    session.memory = {"0x7ffe0010": "2", "0x7ffe0014": "2"}
    inside = inspector.collect(_at("swap", 4))

    (caller,) = inside.callers
    assert (caller.depth, caller.func, caller.line) == (0, "main", 10)
    values = {v.name: v.value for v in caller.variables}
    assert values == {"x": "2", "y": "2", "steps": "0"}
    assert all(v.frame_level == 1 and v.owner_func == "main" for v in caller.variables)
    # Nothing re-reads ``steps`` (its address is never taken), and no ``&`` is
    # evaluated again for main or for swap's locals.
    assert sorted(_evaluated(session)) == ["*(int *)(0x7ffe0010)", "*(int *)(0x7ffe0014)"]
    # The merged frame variables (pointer-graph roots) see the fresh value too.
    merged = {v.name: v.value for v in inside.variables if v.frame_level == 1}
    assert merged["x"] == "2"


def test_a_dead_frame_never_keeps_its_addresses() -> None:
    source = CSourceIndex(SOURCE)
    session = FakeSession()
    inspector = FrameInspector(cast(GdbSession, session), source, ScopeFilter(source), "main.c")

    session.stack = [{"func": "main", "file": "main.c", "line": "10"}]
    session.variables = [_variable("x", "1"), _variable("y", "2")]
    session.addresses = {"x": "0x7ffe0010", "y": "0x7ffe0014"}
    inspector.collect(_at("main", 10))

    # Out of scope (a different block): the address is dropped, then captured again.
    session.variables = [_variable("y", "2")]
    inspector.collect(_at("main", 11))
    session.sent.clear()
    session.variables = [_variable("x", "5"), _variable("y", "2")]
    session.addresses["x"] = "0x7ffe0020"
    inspector.collect(_at("main", 10))
    assert _evaluated(session) == ["&x"]
