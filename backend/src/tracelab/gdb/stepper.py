"""Advance the inferior one user-visible source line at a time.

``trace_mode="into"`` issues ``-exec-step`` on lines that call a non-libc function, or
call through a pointer (which may hold one), and ``-exec-next`` otherwise; ``"over"``
always issues ``-exec-next``.
``step-mode`` is off, so GDB steps over functions without line info, but libc
*with* debug info (``libc6-dbg``) or inline code from system headers can still
be entered. Any stop outside the user's source file is treated as foreign and
left with ``-exec-finish``; when that lands back mid-way through the line we
started from, the original step command is re-issued so the rest of the line
(including another user call on it) runs. Reaching the libc entry frames means
``main`` has returned.

A callee returning lands mid-way through its caller's line. GDB finishes such a line
with the stepping mode of the frame that started the command, so a plain step out of
the callee would step *over* every later user call on that line (``use(make())``
would never enter ``use``). In ``into`` mode, stepping off a function's closing brace
therefore finishes the frame and re-issues the step from the caller's line, unless
the return address already starts a new line. When a user callee returns mid-way
through a line that itself closes its function (a one-line function,
``{ return make(x); }``), that frame is finished too, so the value it returns stays
observable and the caller's line is stepped in the caller's own mode (another user call
left on that line runs unstopped; the allocator journal still sees its heap effects).
No stop is ever reported mid-line.
"""

from __future__ import annotations

from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.scope_filter import ScopeFilter
from tracelab.contracts.protocol import TraceMode
from tracelab.gdb.errors import StepBudgetExceeded
from tracelab.gdb.session import GdbSession, StopEvent, StopLocation

SYSTEM_ENTRY_FUNCTIONS = frozenset(
    {"__libc_start_call_main", "__libc_start_main", "_start", "exit", "__GI_exit", "_dl_fini"}
)
"""The C runtime's entry and exit path: reaching one ends the trace."""
FOREIGN_PATH_PREFIXES = ("/usr/include/", "/usr/lib/", "/usr/src/", "/lib/", "/build/")
MAX_HOPS_PER_STEP = 64
MAX_HOPS_STEPPING_IN = MAX_HOPS_PER_STEP // 2
"""Past these hops the rest of the line is stepped over: a one-line loop calling library
code with debug info through a pointer enters and leaves it on every turn."""
RUNTIME_CALLERS_OF_MAIN = frozenset({"__libc_start_call_main", "__libc_start_main"})
UNNAMED_FRAMES = frozenset({"", "??"})
"""How GDB names a frame of a stripped library (no symbols, no line)."""


class Stepper:
    def __init__(
        self,
        session: GdbSession,
        source: CSourceIndex,
        scopes: ScopeFilter,
        *,
        source_name: str,
        mode: TraceMode = "into",
        max_steps: int,
    ) -> None:
        self.session = session
        self.source = source
        self.scopes = scopes
        self.source_name = source_name
        self.mode: TraceMode = mode
        self.max_steps = max_steps
        self.location: StopLocation | None = None
        self.steps = 0
        self.termination: StopEvent | None = None
        """The exit / crash / error stop that ended the trace, if any."""
        self.returned_from_main = False
        """``main`` returned normally: the process is alive in the C runtime."""
        self.transit: tuple[str, str] | None = None
        """``(callee, value)`` a user callee returned during the last step and that is
        still in flight: the stop is the closing brace of the frame it returned into
        (``return f(x);``), so the value sits in the return register, shown by no
        variable."""
        self.returned: list[tuple[int, str, str]] = []
        """``(level, callee, value)`` of every value a user callee returned during the last
        step, ``level`` being the stack depth of the frame it returned into (``main`` is
        0). Returned mid-line, it may sit in that frame's temporaries only, until the
        line completes."""

    def is_user_location(self, loc: StopLocation | None) -> bool:
        if loc is None or loc.line <= 0:
            return False
        if loc.fullname.startswith(FOREIGN_PATH_PREFIXES):
            return False
        if loc.file:
            return loc.file == self.source_name
        return loc.func in self.source.defined_functions

    def begin(self, stop: StopEvent) -> bool:
        """Accept the initial stop at ``main``; ``False`` if the program never got there."""
        if stop.terminal or not self.is_user_location(stop.location):
            self.termination = stop
            return False
        self.location = stop.location
        return True

    def step(self, depth: int) -> bool:
        """Advance to the next user line. ``False`` once the program is done."""
        if self.location is None:
            return False
        if self.steps >= self.max_steps:
            raise StepBudgetExceeded(f"trace exceeded the {self.max_steps}-step limit")
        origin = self.location
        self.scopes.mark_executed(depth, origin.line)
        self.transit = None
        self.returned = []
        level = depth
        returned: tuple[str, str] | None = None

        # ``anchor`` is the line being completed: a finish that lands back on it
        # (mid-line) re-issues ``command`` so the rest of the line runs.
        # ``user_return``: the last finish left a user frame (not a foreign one).
        anchor = self._return_site(origin, depth)
        if anchor is not None:
            stop = self.session.execute("-exec-finish")
            after_finish = user_return = True
            returned = self._returned(origin.func, stop)
            level -= 1
            self._record(level, returned)
        else:
            anchor = origin
            stop = self.session.execute(self._command(origin.line))
            after_finish = user_return = False
        command = self._command(anchor.line)

        for hop in range(MAX_HOPS_PER_STEP):
            if stop.terminal:
                return self._end(stop)
            if stop.reason == "error":
                if after_finish:
                    return self._end(stop)
                stop = self.session.execute("-exec-finish")
                after_finish, user_return = True, False
                continue
            loc = stop.location
            if anchor.func == "main" and self._main_returned(stop, after_finish=after_finish):
                self.returned_from_main = True
                return self._end(None)
            if loc is None or loc.func in SYSTEM_ENTRY_FUNCTIONS:
                return self._end(None)
            if self.is_user_location(loc):
                if after_finish and loc.func == anchor.func and loc.line == anchor.line:
                    outer = self._outer_site(anchor) if user_return else None
                    if outer is not None:
                        # A user callee returned into a line that closes its own
                        # function: finish that frame too, then step the caller's line.
                        stop = self.session.execute("-exec-finish")
                        returned = self._returned(anchor.func, stop)
                        level -= 1
                        self._record(level, returned)
                        anchor, command = outer, self._command(outer.line)
                        continue
                    stepping_in = hop < MAX_HOPS_STEPPING_IN
                    stop = self.session.execute(command if stepping_in else "-exec-next")
                    after_finish = user_return = False
                    continue
                if returned and loc.func == anchor.func and self._closes_function(loc):
                    self.transit = returned
                self.location = loc
                self.steps += 1
                return True
            stop = self.session.execute("-exec-finish")
            after_finish, user_return = True, False
        return self._end(None)

    def _record(self, level: int, returned: tuple[str, str] | None) -> None:
        if returned is not None:
            self.returned.append((level, *returned))

    @staticmethod
    def _returned(callee: str, stop: StopEvent) -> tuple[str, str] | None:
        """``(callee, value)`` when ``stop`` finished ``callee`` with a return value."""
        if stop.reason == "function-finished" and stop.return_value:
            return (callee, stop.return_value)
        return None

    def _command(self, line: int) -> str:
        into = self.mode == "into" and self.source.has_user_call(line)
        return "-exec-step" if into else "-exec-next"

    def _return_site(self, origin: StopLocation, depth: int) -> StopLocation | None:
        """The user call site the next step returns to, when it must be finished there.

        Only in ``into`` mode, from the closing-brace line of a function with a user
        caller, and only when that line calls nothing itself (``finish`` would run
        such a call unseen).
        """
        if self.mode != "into" or depth < 1 or self.source.has_user_call(origin.line):
            return None
        return self._outer_site(origin)

    def _outer_site(self, loc: StopLocation) -> StopLocation | None:
        """The user call site frame 0 returns to, when ``loc`` closes that frame's function."""
        if not self._closes_function(loc):
            return None
        caller = self.session.caller_location()
        return caller if self.is_user_location(caller) else None

    def _closes_function(self, loc: StopLocation) -> bool:
        """``loc`` is the closing-brace line of its function (the frame returns next)."""
        span = self.source.function_span(loc.func, loc.line)
        return span is not None and span.end_line == loc.line

    @staticmethod
    def _main_returned(stop: StopEvent, *, after_finish: bool) -> bool:
        """A step from ``main`` reached the C runtime frame it returns to.

        That frame is named, or unnamed without a line on a stripped libc. A signal stop
        is never a return: it can halt anywhere inside a library call made from ``main``.
        An unnamed frame counts only when the step command itself stopped there (with
        step-mode off a step never stops inside code without line info, so it left
        ``main``): a finish out of a library frame lands in that frame's caller, which may
        be a stripped library called from ``main``, still live.
        """
        loc = stop.location
        if loc is None or stop.reason == "signal-received":
            return False
        if loc.func in RUNTIME_CALLERS_OF_MAIN:
            return True
        return not after_finish and loc.func in UNNAMED_FRAMES and loc.line <= 0

    def _end(self, stop: StopEvent | None) -> bool:
        self.termination = stop
        self.location = None
        return False
