"""Frame reads through the extension: live caller values, frozen caller visibility."""

from __future__ import annotations

from typing import cast

from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.scope_filter import ScopeFilter
from tracelab.gdb.extension import RawFrame, RawVar
from tracelab.gdb.frames import FrameInspector
from tracelab.gdb.mi_transport import MiResult
from tracelab.gdb.session import GdbSession, StopLocation


def _at(func: str, line: int) -> StopLocation:
    return StopLocation(func=func, file="main.c", fullname="/w/main.c", line=line)


FOR_SOURCE = """\
int next(int i) {
    return i + 1;
}
int main(void) {
    int total = 0;
    for (int i = next(0); i < 3; i++) {
        total += i;
    }
    return total;
}
"""


class FakeExtension:
    def __init__(self) -> None:
        self.frames_reply: tuple[RawFrame, ...] = ()
        self.calls = 0

    def frames(self, source_name: str, max_frames: int) -> tuple[RawFrame, ...]:
        self.calls += 1
        return self.frames_reply


class ExtensionSession:
    def __init__(self) -> None:
        self.extension = FakeExtension()

    def commands(self, cmds: list[str]) -> list[MiResult]:
        raise AssertionError(f"no MI reads expected, got {cmds}")


def _raw_var(name: str, value: str | None, vtype: str = "int", line: int = 0) -> RawVar:
    return RawVar(name=name, type=vtype, value=value, is_argument=False, decl_line=line)


def _raw_frame(level: int, func: str, line: int, *variables: RawVar) -> RawFrame:
    return RawFrame(level, func, "main.c", "/w/main.c", line, tuple(variables))


def test_extension_callers_are_read_live_with_frozen_visibility() -> None:
    source = CSourceIndex(FOR_SOURCE)
    session = ExtensionSession()
    scopes = ScopeFilter(source)
    inspector = FrameInspector(cast(GdbSession, session), source, scopes, "main.c")

    # main on the ``for`` header, first visit: ``i`` is not initialised yet.
    session.extension.frames_reply = (
        _raw_frame(0, "main", 6, _raw_var("total", "0", line=5), _raw_var("i", "-99", line=6)),
    )
    first = inspector.collect(_at("main", 6))
    assert [v.name for v in first.variables] == ["total"]
    scopes.mark_executed(0, 6)  # the stepper marks the line before stepping into next()

    # Inside next(): main is suspended on line 6, now marked executed. Its visible set
    # is the one it had as the leaf, while values are read live.
    session.extension.frames_reply = (
        _raw_frame(0, "next", 2, RawVar("i", "int", "0", True, 1)),
        _raw_frame(1, "main", 6, _raw_var("total", "7", line=5), _raw_var("i", "-99", line=6)),
    )
    inside = inspector.collect(_at("next", 2))
    (caller,) = inside.callers
    assert {v.name: v.value for v in caller.variables} == {"total": "7"}
    assert session.extension.calls == 2


def test_extension_caller_never_seen_as_leaf_uses_its_suspended_line() -> None:
    source = CSourceIndex(FOR_SOURCE)
    session = ExtensionSession()
    inspector = FrameInspector(cast(GdbSession, session), source, ScopeFilter(source), "main.c")
    session.extension.frames_reply = (
        _raw_frame(0, "next", 2, RawVar("i", "int", "0", True, 1)),
        _raw_frame(1, "main", 6, _raw_var("total", "3", line=5), _raw_var("i", "-99", line=6)),
    )
    inside = inspector.collect(_at("next", 2))
    (caller,) = inside.callers
    assert {v.name: v.value for v in caller.variables} == {"total": "3"}


UNDERSCORE_SOURCE = """\
int _tick(int x) {
    return x + 1;
}
int main(void) {
    int total = 0;
    total = _tick(total);
    return total;
}
"""


def test_an_underscore_named_source_function_is_a_user_frame() -> None:
    """Frames come filtered to the source file: a ``_``-named function there is the
    program's own, so it is on the call stack and counts in the depth."""
    source = CSourceIndex(UNDERSCORE_SOURCE)
    session = ExtensionSession()
    inspector = FrameInspector(cast(GdbSession, session), source, ScopeFilter(source), "main.c")
    session.extension.frames_reply = (
        _raw_frame(0, "_tick", 2, RawVar("x", "int", "4", True, 1)),
        _raw_frame(1, "main", 6, _raw_var("total", "4", line=5)),
    )
    snapshot = inspector.collect(_at("_tick", 2))
    assert snapshot.call_stack == ("main", "_tick")
    assert snapshot.depth == 1
    assert [(v.name, v.value, v.owner_func) for v in snapshot.variables] == [
        ("x", "4", "_tick"),
        ("total", "4", "main"),
    ]
    (caller,) = snapshot.callers
    assert (caller.depth, caller.func, caller.line) == (0, "main", 6)


def test_an_underscore_named_callee_keeps_its_callers_visibility() -> None:
    source = CSourceIndex(UNDERSCORE_SOURCE)
    session = ExtensionSession()
    scopes = ScopeFilter(source)
    inspector = FrameInspector(cast(GdbSession, session), source, scopes, "main.c")
    # main on line 6 as the leaf: ``total`` is visible; ``hidden`` is declared later.
    session.extension.frames_reply = (
        _raw_frame(0, "main", 6, _raw_var("total", "0", line=5), _raw_var("hidden", "9", line=7)),
    )
    assert [v.name for v in inspector.collect(_at("main", 6)).variables] == ["total"]
    scopes.mark_executed(0, 6)
    session.extension.frames_reply = (
        _raw_frame(0, "_tick", 2, RawVar("x", "int", "0", True, 1)),
        _raw_frame(1, "main", 6, _raw_var("total", "0", line=5), _raw_var("hidden", "9", line=7)),
    )
    inside = inspector.collect(_at("_tick", 2))
    (caller,) = inside.callers
    assert [v.name for v in caller.variables] == ["total"]  # main's leaf-time set, kept
