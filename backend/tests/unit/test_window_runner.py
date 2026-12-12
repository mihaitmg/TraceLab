from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any, cast

import pytest

from tracelab.analysis.c_source import CSourceIndex
from tracelab.contracts.protocol import WindowBound
from tracelab.gdb.errors import GdbProcessError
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
        self.stops: list[StopEvent] = []
        """Scripted stops for ``continue_until``, in order (default: a stop on line 8)."""

    def command(self, command: str) -> MiResult:
        self.sent.append(command)
        return self.reply(command)

    def commands(self, commands: Sequence[str]) -> list[MiResult]:
        return [self.command(c) for c in commands]

    def continue_until(self, command: str, waiting_for: str) -> StopEvent:
        self.continued.append((command, waiting_for))
        if self.stops:
            return self.stops.pop(0)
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


def test_a_fast_forward_gdb_refuses_is_a_debugger_error_not_an_unreached_start() -> None:
    runner, session = _runner(
        lambda c: _bkpt("7", 8) if c.startswith("-break-insert") else _default(c)
    )
    runner.arm(WindowBound(line=6, hit=2), _at(4))
    session.stops = [StopEvent("error", error="Cannot insert breakpoint 7.")]
    with pytest.raises(GdbProcessError, match=r"start line 8.*Cannot insert breakpoint 7"):
        runner.fast_forward(_at(4))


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


def test_the_arrival_at_main_on_a_sentinel_line_ran_before_the_window() -> None:
    def reply(command: str) -> MiResult:
        if command == "-break-info":
            return _table([{"number": "105", "times": "1"}])  # the opening arrival only
        return _default(command)

    # main stopped on line 5, which ran once natively before its 2nd hit opened the window.
    runner, _ = _runner(reply)
    runner.arm(WindowBound(line=5, hit=2), _at(5))
    runner.watch_retention()
    assert runner.sentinel_hits() == frozenset({5})


def test_tail_sentinels_count_every_hit_without_the_opening_adjustment() -> None:
    def reply(command: str) -> MiResult:
        if command == "-break-info":
            return _table([{"number": "105", "times": "1"}])
        return _default(command)

    # The same counts as an opening on line 5: after the stop bound, that hit is the tail's.
    runner, _ = _runner(reply)
    runner.arm(WindowBound(line=5), _at(4))
    runner.watch_retention()
    assert runner.sentinel_hits(opening=False) == frozenset({5})


def test_retention_among_keeps_only_retention_lines() -> None:
    runner, _ = _runner(_default)
    assert runner.retention_among([4, 5, None]) == frozenset({5})


def _counted(times: dict[str, int]) -> Reply:
    """Breakpoint replies whose ``-break-info N`` reports ``times[N]`` hits."""

    def reply(command: str) -> MiResult:
        if command.startswith("-break-insert"):
            return _bkpt("9", 8)
        if command.startswith("-break-info "):
            number = command.split()[1]
            return _table([{"number": number, "times": str(times.get(number, 0))}])
        return _default(command)

    return reply


def test_the_stop_bound_counts_breakpoint_hits_from_the_program_start() -> None:
    times: dict[str, int] = {}
    runner, session = _runner(_counted(times))
    assert runner.arm_stop(WindowBound(line=6, hit=3), _at(4).location) == 8
    # A counter, like the start bound: it never stops and counts every hit.
    assert session.sent == [f"-break-insert -i {NEVER_STOP} target.c:6"]
    here = StopLocation("main", "target.c", "", 8)
    elsewhere = StopLocation("main", "target.c", "", 7)
    times["9"] = 2  # two hits ran before or inside the window
    assert runner.stop_reached(here) is False
    sent = len(session.sent)
    assert runner.stop_reached(elsewhere) is False
    assert len(session.sent) == sent  # no query away from the stop line
    times["9"] = 3
    assert runner.stop_reached(here) is True
    assert session.sent[-2:] == ["-break-info 9", "-break-delete 9"]


def test_the_stop_at_main_on_the_stop_line_is_its_first_hit() -> None:
    times = {"9": 0}
    runner, _ = _runner(_counted(times))
    runner.arm_stop(WindowBound(line=6, hit=2), _at(8).location)
    here = StopLocation("main", "target.c", "", 8)
    assert runner.stop_reached(here) is False  # the arrival at main, counted as hit 1
    times["9"] = 1
    assert runner.stop_reached(here) is True


def _depth(*depths: int) -> Reply:
    """``-stack-info-depth`` replies, in order (the last one repeats)."""
    queue = list(depths)

    def reply(command: str) -> MiResult:
        if command == "-stack-info-depth":
            depth = queue.pop(0) if len(queue) > 1 else queue[0]
            return MiResult(0, "done", {"depth": str(depth)})
        return _default(command)

    return reply


def _finished(func: str, line: int = 0, reason: str = "") -> StopEvent:
    file = "target.c" if line else ""
    return StopEvent(reason, StopLocation(func, file, "", line))


CALLBACK = StopLocation("compare", "target.c", "", 8)


def test_the_tail_finishes_library_frames_between_the_stop_and_main() -> None:
    # Five frames deep, one of them inline: one finish leaves two, so main comes sooner.
    runner, session = _runner(_depth(5, 1))
    runner.arm_stop(WindowBound(line=8), _at(4).location)
    session.stops = [
        _finished("??", reason="function-finished"),
        _finished("qsort_r"),  # a frame without symbols: no reason
        _finished("main", 7),
        _finished("??", reason="function-finished"),
    ]
    tail = runner.finish_to_main_return(CALLBACK)
    assert tail.main_returned is True
    assert [c for c, _ in session.continued] == ["-exec-finish"] * 4
    assert "stopped on line 8" in session.continued[0][1]
    # past-main only for main's own finish, after main proved to be the outermost frame.
    queries = [
        c for c in session.sent if c in {"-stack-info-depth", "-gdb-set backtrace past-main on"}
    ]
    assert queries == ["-stack-info-depth", "-stack-info-depth", "-gdb-set backtrace past-main on"]


def test_the_tail_finishes_a_recursive_main_only_as_the_outermost_frame() -> None:
    runner, session = _runner(_depth(3, 2, 1))
    runner.arm_stop(WindowBound(line=8), _at(4).location)
    session.stops = [_finished("main", 7), _finished("main", 7), _finished("??")]
    tail = runner.finish_to_main_return(CALLBACK)
    assert tail.main_returned is True
    assert len(session.continued) == 3


def test_the_tail_never_takes_a_library_frame_for_main_returning() -> None:
    runner, session = _runner(_depth(2))
    runner.arm_stop(WindowBound(line=8), _at(4).location)
    session.stops = [_finished("??"), _finished("??")]
    tail = runner.finish_to_main_return(CALLBACK)
    assert tail.main_returned is False
    assert len(session.continued) == 2
    assert "-gdb-set backtrace past-main on" not in session.sent


def test_an_error_stop_ends_the_tail_with_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    runner, session = _runner(_depth(2))
    runner.arm_stop(WindowBound(line=8), _at(4).location)
    session.stops = [StopEvent("error", error='"finish" not meaningful')]
    tail = runner.finish_to_main_return(CALLBACK)
    assert tail.main_returned is False
    assert tail.stop.reason == "error"
    assert '"finish" not meaningful' in caplog.text


def test_an_exit_during_the_tail_is_no_main_return() -> None:
    runner, session = _runner(_depth(2))
    runner.arm_stop(WindowBound(line=8), _at(4).location)
    session.stops = [StopEvent("exited", exit_code=3)]
    tail = runner.finish_to_main_return(CALLBACK)
    assert (tail.main_returned, tail.stop.exit_code) == (False, 3)


def test_an_unreadable_stack_depth_is_a_debugger_error() -> None:
    runner, _ = _runner(lambda _c: MiResult(0, "error", {"msg": "No stack."}))
    with pytest.raises(GdbProcessError, match="No stack"):
        runner.finish_to_main_return(CALLBACK)
