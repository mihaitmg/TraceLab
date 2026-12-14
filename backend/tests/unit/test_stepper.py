"""Stepper decisions against a scripted debugger: returns, the C runtime and foreign frames."""

from __future__ import annotations

from typing import cast

from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.scope_filter import ScopeFilter
from tracelab.contracts.protocol import TraceMode
from tracelab.gdb.session import GdbSession, StopEvent, StopLocation
from tracelab.gdb.stepper import Stepper

SOURCE = """\
#include <stdlib.h>
static int *make(void) {
    return malloc(4);
}
static void use(int *p) {
    free(p);
}
int main(void) {
    use(make());
    exit(0);
    return 0;
}
"""
LINES = {text.strip(): n for n, text in enumerate(SOURCE.splitlines(), start=1)}
MAKE_END = 4
MAIN_END = 12


def user(func: str, line: int) -> StopLocation:
    return StopLocation(func=func, file="target.c", fullname="/w/target.c", line=line)


def stop(location: StopLocation | None, reason: str = "end-stepping-range") -> StopEvent:
    return StopEvent(reason=reason, location=location)


class ScriptedSession:
    def __init__(
        self,
        stops: list[StopEvent],
        caller: StopLocation | None = None,
        callers: list[StopLocation] | None = None,
    ) -> None:
        self.stops = list(stops)
        self.caller = caller
        self.callers = list(callers or [])
        """Successive frame-1 locations (one per query); ``caller`` once they run out."""
        self.sent: list[str] = []

    def execute(self, command: str) -> StopEvent:
        self.sent.append(command)
        return self.stops.pop(0)

    def caller_location(self) -> StopLocation | None:
        self.sent.append("caller")
        return self.callers.pop(0) if self.callers else self.caller


def stepper_at(
    session: ScriptedSession,
    location: StopLocation,
    mode: TraceMode = "into",
    source_text: str = SOURCE,
) -> Stepper:
    source = CSourceIndex(source_text)
    stepper = Stepper(
        cast(GdbSession, session),
        source,
        ScopeFilter(source),
        source_name="target.c",
        mode=mode,
        max_steps=100,
    )
    assert stepper.begin(stop(location, reason="breakpoint-hit"))
    return stepper


# --------------------------------------------------------------------------- returns
def test_return_mid_line_steps_the_rest_of_the_caller_line_into_user_calls() -> None:
    # ``use(make())``: after ``make`` returns, ``use`` must be stepped into, not over.
    call_line = LINES["use(make());"]
    session = ScriptedSession(
        [stop(user("main", call_line), "function-finished"), stop(user("use", 6))],
        caller=user("main", call_line),
    )
    stepper = stepper_at(session, user("make", MAKE_END))
    assert stepper.step(1)
    assert stepper.location == user("use", 6)
    assert session.sent == ["caller", "-exec-finish", "-exec-step"]


def test_return_landing_on_a_new_line_stops_there() -> None:
    call_line = LINES["use(make());"]
    session = ScriptedSession(
        [stop(user("main", call_line + 1), "function-finished")],
        caller=user("main", call_line),
    )
    stepper = stepper_at(session, user("make", MAKE_END))
    assert stepper.step(1)
    assert stepper.location == user("main", call_line + 1)
    assert session.sent == ["caller", "-exec-finish"]


def test_return_into_a_foreign_caller_keeps_the_plain_step() -> None:
    foreign = StopLocation(func="qsort", file="", fullname="", line=0)
    session = ScriptedSession([stop(user("main", 9))], caller=foreign)
    stepper = stepper_at(session, user("make", MAKE_END))
    assert stepper.step(1)
    assert session.sent == ["caller", "-exec-next"]


def test_over_mode_returns_with_a_plain_next() -> None:
    session = ScriptedSession([stop(user("main", 10))], caller=user("main", 9))
    stepper = stepper_at(session, user("make", MAKE_END), mode="over")
    assert stepper.step(1)
    assert session.sent == ["-exec-next"]


def test_closing_brace_of_main_is_not_finished() -> None:
    runtime = StopLocation(func="__libc_start_call_main", file="", fullname="", line=74)
    session = ScriptedSession([stop(runtime)])
    stepper = stepper_at(session, user("main", MAIN_END))
    assert not stepper.step(0)
    assert session.sent == ["-exec-next"]


def test_returning_a_function_pointer_mid_line_steps_into_what_it_calls() -> None:
    source = """\
int up(int n) {
    return n + 1;
}
int (*pick(void))(int) {
    return up;
}
int main(void) {
    return pick()(4);
}
"""
    session = ScriptedSession(
        [stop(user("main", 8), "function-finished"), stop(user("up", 2))], caller=user("main", 8)
    )
    stepper = stepper_at(session, user("pick", 6), source_text=source)
    assert stepper.step(1)
    assert stepper.location == user("up", 2)
    assert session.sent == ["caller", "-exec-finish", "-exec-step"]


def test_a_line_calling_library_code_many_times_is_finished_not_abandoned() -> None:
    """``for (...) (*out)("x");`` with libc debug symbols: each call is entered and left."""
    source = """\
int main(void) {
    for (int i = 0; i < 100; i++) (*out)(0);
    return 0;
}
"""
    libc = StopLocation(func="puts", file="ioputs.c", fullname="/usr/src/libio/ioputs.c", line=35)

    class Looping(ScriptedSession):
        def execute(self, command: str) -> StopEvent:
            self.sent.append(command)
            if command == "-exec-step":
                return stop(libc)
            return stop(user("main", 2 if command == "-exec-finish" else 3))

    session = Looping([])
    stepper = stepper_at(session, user("main", 2), source_text=source)
    assert stepper.step(0)
    assert stepper.location == user("main", 3)
    assert session.sent[-1] == "-exec-next"


# --------------------------------------------------------------------------- end of main
def test_step_from_main_into_libc_start_call_main_means_main_returned() -> None:
    runtime = StopLocation(
        func="__libc_start_call_main",
        file="libc_start_call_main.h",
        fullname="./csu/../sysdeps/nptl/libc_start_call_main.h",
        line=74,
    )
    session = ScriptedSession([stop(runtime)])
    stepper = stepper_at(session, user("main", MAIN_END))
    assert not stepper.step(0)
    assert stepper.returned_from_main
    assert stepper.termination is None
    assert stepper.location is None


def test_step_from_main_into_an_unnamed_runtime_frame_means_main_returned() -> None:
    # A stripped libc: GDB reports the caller of ``main`` as ``??`` without a line.
    session = ScriptedSession([stop(StopLocation(func="??", file="", fullname="", line=0))])
    stepper = stepper_at(session, user("main", MAIN_END))
    assert not stepper.step(0)
    assert stepper.returned_from_main
    assert session.sent == ["-exec-next"]


def test_unnamed_frame_outside_main_is_finished_as_foreign_code() -> None:
    unnamed = StopLocation(func="??", file="", fullname="", line=0)
    session = ScriptedSession([stop(unnamed), stop(user("main", 9))], caller=None)
    stepper = stepper_at(session, user("use", 6))
    assert stepper.step(1)
    assert not stepper.returned_from_main
    assert session.sent == ["-exec-next", "-exec-finish"]


def test_exit_from_main_is_not_a_return() -> None:
    exited = StopEvent(reason="exited-normally", exit_code=0)
    session = ScriptedSession([exited])
    stepper = stepper_at(session, user("main", LINES["exit(0);"]))
    assert not stepper.step(0)
    assert not stepper.returned_from_main
    assert stepper.termination == exited


# --------------------------------------------------------------------------- values in flight
def test_value_returned_into_a_closing_brace_stays_in_transit() -> None:
    # ``return f(x);`` completed: at the closing brace the value is only in a register.
    call_line = LINES["use(make());"]
    returned = StopEvent(
        reason="function-finished",
        location=user("main", call_line),
        return_value="(int *) 0x4052a0",
    )
    session = ScriptedSession([returned, stop(user("main", MAIN_END))], user("main", call_line))
    stepper = stepper_at(session, user("make", MAKE_END))
    assert stepper.step(1)
    assert stepper.transit == ("make", "(int *) 0x4052a0")


def test_value_returned_into_a_later_line_is_not_in_transit() -> None:
    call_line = LINES["use(make());"]
    returned = StopEvent(
        reason="function-finished",
        location=user("main", call_line),
        return_value="(int *) 0x4052a0",
    )
    session = ScriptedSession(
        [returned, stop(user("main", call_line + 1))], user("main", call_line)
    )
    stepper = stepper_at(session, user("make", MAKE_END))
    assert stepper.step(1)
    assert stepper.transit is None


# --------------------------------------------------------------------------- one-line functions
ONE_LINERS = """\
#include <stdlib.h>
static int *make(void) {
    return malloc(4);
}
static int *wrap(void) { return make(); }
static int *twice(void) { make(); return make(); }
static int *outer(void) {
    return wrap();
}
static void use(int *p) {
    free(p);
}
int main(void) {
    use(wrap());
    return 0;
}
"""
ONE = {text.strip(): n for n, text in enumerate(ONE_LINERS.splitlines(), start=1)}


def finished(location: StopLocation, value: str = "") -> StopEvent:
    return StopEvent(reason="function-finished", location=location, return_value=value)


def test_return_into_a_one_line_function_finishes_it_and_steps_the_caller_line() -> None:
    # ``use(wrap())``: ``make`` returns mid-way through ``wrap``'s only line; stepping
    # from there would step *over* ``use``.
    wrap_line, call_line = ONE["static int *wrap(void) { return make(); }"], ONE["use(wrap());"]
    session = ScriptedSession(
        [
            finished(user("wrap", wrap_line), "(int *) 0x4052a0"),
            finished(user("main", call_line), "(int *) 0x4052a0"),
            stop(user("use", ONE["free(p);"])),
        ],
        callers=[user("wrap", wrap_line), user("main", call_line)],
    )
    stepper = stepper_at(session, user("make", MAKE_END), source_text=ONE_LINERS)
    assert stepper.step(2)
    assert stepper.location == user("use", ONE["free(p);"])
    assert session.sent == ["caller", "-exec-finish", "caller", "-exec-finish", "-exec-step"]
    assert stepper.transit is None
    # Both values landed mid-line: in ``wrap`` (depth 1), then in ``main`` (depth 0).
    assert stepper.returned == [(1, "make", "(int *) 0x4052a0"), (0, "wrap", "(int *) 0x4052a0")]


def test_value_returned_through_a_one_line_function_stays_in_transit() -> None:
    wrap_line, outer_line = ONE["static int *wrap(void) { return make(); }"], ONE["return wrap();"]
    outer_end = outer_line + 1
    session = ScriptedSession(
        [
            finished(user("wrap", wrap_line), "(int *) 0x4052a0"),
            finished(user("outer", outer_line), "(int *) 0x4052a0"),
            stop(user("outer", outer_end)),
        ],
        callers=[user("wrap", wrap_line), user("outer", outer_line)],
    )
    stepper = stepper_at(session, user("make", MAKE_END), source_text=ONE_LINERS)
    assert stepper.step(3)
    assert stepper.location == user("outer", outer_end)
    assert stepper.transit == ("wrap", "(int *) 0x4052a0")


def test_one_line_function_with_another_user_call_finishes_into_the_caller() -> None:
    twice_line = ONE["static int *twice(void) { make(); return make(); }"]
    session = ScriptedSession(
        [
            finished(user("twice", twice_line), "(int *) 0x4052a0"),
            finished(user("main", 99)),
        ],
        callers=[user("twice", twice_line), user("main", 98)],
    )
    stepper = stepper_at(session, user("make", MAKE_END), source_text=ONE_LINERS)
    assert stepper.step(2)
    assert stepper.location == user("main", 99)
    assert session.sent == ["caller", "-exec-finish", "caller", "-exec-finish"]


def test_one_line_function_returning_into_a_foreign_caller_steps_on() -> None:
    wrap_line = ONE["static int *wrap(void) { return make(); }"]
    foreign = StopLocation(func="qsort", file="", fullname="", line=0)
    session = ScriptedSession(
        [finished(user("wrap", wrap_line)), stop(user("main", 99))],
        callers=[user("wrap", wrap_line), foreign],
    )
    stepper = stepper_at(session, user("make", MAKE_END), source_text=ONE_LINERS)
    assert stepper.step(2)
    assert session.sent == ["caller", "-exec-finish", "caller", "-exec-step"]


def test_foreign_finish_into_a_one_line_function_is_not_a_user_return() -> None:
    # ``make`` is entered fresh from ``wrap``'s line; a libc call finished back onto
    # that line must re-step it, not finish ``wrap`` (``make`` has not run yet).
    wrap_line = ONE["static int *wrap(void) { return make(); }"]
    libc = StopLocation(func="malloc", file="malloc.c", fullname="/usr/src/malloc.c", line=3)
    session = ScriptedSession(
        [stop(libc), finished(user("wrap", wrap_line)), stop(user("make", 3))]
    )
    stepper = stepper_at(session, user("wrap", wrap_line), source_text=ONE_LINERS)
    assert stepper.step(1)
    assert stepper.location == user("make", 3)
    assert session.sent == ["-exec-step", "-exec-finish", "-exec-step"]


def test_signal_stop_in_an_unnamed_frame_is_not_main_returning() -> None:
    unnamed = StopLocation(func="??", file="", fullname="", line=0)
    session = ScriptedSession(
        [
            StopEvent(reason="signal-received", signal_name="SIGTRAP", location=unnamed),
            stop(user("main", 10)),
        ]
    )
    stepper = stepper_at(session, user("main", LINES["use(make());"]))
    stepper.step(0)
    assert not stepper.returned_from_main


def test_finishing_a_library_frame_into_an_unnamed_caller_is_not_main_returning() -> None:
    # main -> stripped library (``??``) -> libc with line info: finishing the libc frame
    # lands in the stripped one while main is live. Only a step issued from main itself
    # reaching ``??`` is main's return.
    call_line = LINES["use(make());"]
    libc = StopLocation(func="memcpy", file="memcpy.c", fullname="/usr/src/memcpy.c", line=7)
    unnamed = StopLocation(func="??", file="", fullname="", line=0)
    session = ScriptedSession(
        [
            stop(libc),
            finished(unnamed),
            finished(user("main", call_line)),
            stop(user("make", 3)),
        ]
    )
    stepper = stepper_at(session, user("main", call_line))
    assert stepper.step(0)
    assert not stepper.returned_from_main
    assert stepper.location == user("make", 3)
    assert session.sent == ["-exec-step", "-exec-finish", "-exec-finish", "-exec-step"]
