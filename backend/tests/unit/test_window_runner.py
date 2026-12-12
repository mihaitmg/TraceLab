from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any, cast

import pytest

from tracelab.analysis.c_source import CSourceIndex
from tracelab.contracts.protocol import WindowBound
from tracelab.gdb.mi_transport import MiResult
from tracelab.gdb.session import GdbSession, StopEvent, StopLocation
from tracelab.trace.window import NEVER_STOP, InvalidWindow, WindowRunner

CODE = "\n".join(
    [
        "#include <stdlib.h>",  # 1
        "#include <string.h>",  # 2
        "int main(void) {",  # 3
        '    char *s = strdup("A=1");',  # 4
        "    putenv(s);",  # 5
        "",  # 6
        "    for (int i = 0; i < 9; i++)",  # 7
        "        free(malloc(4));",  # 8
        "    return 0;",  # 9
        "}",  # 10
    ]
)

Reply = Callable[[str], MiResult]


def _bkpt(number: str, line: int) -> MiResult:
    return MiResult(0, "done", {"bkpt": {"number": number, "line": str(line), "times": "0"}})


class FakeSession:
    def __init__(self, reply: Reply) -> None:
        self.sent: list[str] = []
        self.reply = reply
        self.continued: list[tuple[str, str]] = []

    def command(self, command: str) -> MiResult:
        self.sent.append(command)
        return self.reply(command)

    def commands(self, commands: Sequence[str]) -> list[MiResult]:
        return [self.command(c) for c in commands]

    def continue_until(self, command: str, waiting_for: str) -> StopEvent:
        self.continued.append((command, waiting_for))
        return StopEvent("breakpoint-hit", StopLocation("main", "target.c", "", 8))


def _runner(reply: Reply) -> tuple[WindowRunner, FakeSession]:
    session = FakeSession(reply)
    return WindowRunner(cast(GdbSession, session), CSourceIndex(CODE), "target.c"), session


def _at(line: int) -> StopEvent:
    return StopEvent("breakpoint-hit", StopLocation("main", "target.c", "", line))


def _default(command: str) -> MiResult:
    if command.startswith("-break-insert"):
        line = int(command.rsplit(":", 1)[1])
        return _bkpt(str(line + 100), line)
    return MiResult(0, "done")


def test_arm_skips_the_first_hits_and_returns_the_resolved_line() -> None:
    runner, session = _runner(
        lambda c: _bkpt("7", 8) if c.startswith("-break-insert") else _default(c)
    )
    assert runner.arm(WindowBound(line=6, hit=5), _at(4)) == 8
    assert session.sent == ["-break-insert -t -i 4 target.c:6"]
    stop = runner.fast_forward(_at(4))
    assert stop.location is not None
    assert stop.location.line == 8
    assert session.continued == [
        ("-exec-continue", "the recording window's start line 8 was not reached")
    ]


def test_a_line_past_the_source_is_an_invalid_window() -> None:
    runner, session = _runner(_default)
    with pytest.raises(InvalidWindow, match="past the end of the program"):
        runner.arm(WindowBound(line=11), _at(4))
    assert session.sent == []


def test_a_line_gdb_finds_no_code_for_is_an_invalid_window() -> None:
    error = MiResult(0, "error", {"msg": 'No compiled code for line 10 in file "target.c".'})
    runner, _ = _runner(lambda _c: error)
    with pytest.raises(InvalidWindow, match="no code at or after it") as caught:
        runner.arm(WindowBound(line=10), _at(4))
    assert caught.value.error_type == "InvalidWindow"


def test_a_reply_line_beyond_the_source_is_an_invalid_window() -> None:
    runner, _ = _runner(lambda _c: _bkpt("3", 42))
    with pytest.raises(InvalidWindow):
        runner.arm(WindowBound(line=9), _at(4))


def test_the_stop_at_main_counts_as_the_first_hit() -> None:
    runner, session = _runner(_default)
    assert runner.arm(WindowBound(line=4), _at(4)) == 4
    assert session.sent[-1] == "-break-delete 104"
    here = _at(4)
    assert runner.fast_forward(here) is here
    assert session.continued == []

    runner, session = _runner(_default)
    runner.arm(WindowBound(line=4, hit=3), _at(4))
    assert session.sent[-1] == "-break-after 104 1"


def _table(entries: list[dict[str, Any]]) -> MiResult:
    return MiResult(0, "done", {"BreakpointTable": {"body": entries}})


def test_sentinels_report_the_retention_lines_that_ran_and_are_deleted() -> None:
    times = {"105": "1", "108": "0"}

    def reply(command: str) -> MiResult:
        if command == "-break-info":
            return _table(
                [{"number": "1", "times": "3"}]
                + [{"number": n, "times": t} for n, t in times.items()]
            )
        return _default(command)

    runner, session = _runner(reply)
    runner.arm(WindowBound(line=8, hit=2), _at(4))
    runner.watch_retention()
    assert f"-break-insert -i {NEVER_STOP} target.c:5" in session.sent
    assert runner.sentinel_hits() == frozenset({5})
    assert session.sent[-1] == "-break-delete 105"
    assert runner.sentinel_hits() == frozenset()


def test_the_opening_arrival_on_a_sentinel_line_is_not_a_hit() -> None:
    def reply(command: str) -> MiResult:
        if command == "-break-info":
            return _table([{"number": "105", "times": "1"}])
        return _default(command)

    runner, _ = _runner(reply)
    runner.arm(WindowBound(line=5), _at(4))
    runner.watch_retention()
    assert runner.sentinel_hits() == frozenset()


def test_the_stop_bound_counts_recorded_stops_on_its_resolved_line() -> None:
    runner, session = _runner(
        lambda c: _bkpt("9", 8) if c.startswith("-break-insert") else _default(c)
    )
    assert runner.arm_stop(WindowBound(line=6, hit=2)) == 8
    assert session.sent == ["-break-insert -d target.c:6", "-break-delete 9"]
    here = StopLocation("main", "target.c", "", 8)
    elsewhere = StopLocation("main", "target.c", "", 7)
    assert [runner.stop_reached(loc) for loc in (here, elsewhere, here)] == [False, False, True]


def test_finishing_to_main_return_finishes_every_frame_past_main() -> None:
    runner, session = _runner(_default)
    runner.arm_stop(WindowBound(line=8))
    runner.finish_to_main_return(2)
    assert "-gdb-set backtrace past-main on" in session.sent
    assert [c for c, _ in session.continued] == ["-exec-finish"] * 3
    assert "stopped on line 8" in session.continued[0][1]
