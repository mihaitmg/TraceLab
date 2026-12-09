"""Advance the inferior one user-visible source line at a time.

``trace_mode="into"`` issues ``-exec-step`` on lines that call a non-libc
function and ``-exec-next`` otherwise; ``"over"`` always issues ``-exec-next``.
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
the return address already starts a new line. No stop is ever reported mid-line.
"""

from __future__ import annotations

from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.scope_filter import ScopeFilter
from tracelab.contracts.protocol import TraceMode
from tracelab.gdb.errors import StepBudgetExceeded
from tracelab.gdb.frames import SYSTEM_ENTRY_FUNCTIONS
from tracelab.gdb.session import GdbSession, StopEvent, StopLocation

FOREIGN_PATH_PREFIXES = ("/usr/include/", "/usr/lib/", "/usr/src/", "/lib/", "/build/")
MAX_HOPS_PER_STEP = 64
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
        returned: tuple[str, str] | None = None

        # ``anchor`` is the line being completed: a finish that lands back on it
        # (mid-line) re-issues ``command`` so the rest of the line runs.
        anchor = self._return_site(origin, depth)
        if anchor is not None:
            stop = self.session.execute("-exec-finish")
            after_finish = True
            if stop.reason == "function-finished" and stop.return_value:
                returned = (origin.func, stop.return_value)
        else:
            anchor = origin
            stop = self.session.execute(self._command(origin.line))
            after_finish = False
        command = self._command(anchor.line)

        for _ in range(MAX_HOPS_PER_STEP):
            if stop.terminal:
                return self._end(stop)
            if stop.reason == "error":
                if after_finish:
                    return self._end(stop)
                stop = self.session.execute("-exec-finish")
                after_finish = True
                continue
            loc = stop.location
            if origin.func == "main" and self._is_caller_of_main(loc):
                self.returned_from_main = True
                return self._end(None)
            if loc is None or loc.func in SYSTEM_ENTRY_FUNCTIONS:
                return self._end(None)
            if self.is_user_location(loc):
                if after_finish and loc.func == anchor.func and loc.line == anchor.line:
                    stop = self.session.execute(command)
                    after_finish = False
                    continue
                if returned and loc.func == anchor.func and self._closes_function(loc):
                    self.transit = returned
                self.location = loc
                self.steps += 1
                return True
            stop = self.session.execute("-exec-finish")
            after_finish = True
        return self._end(None)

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
        if not self._closes_function(origin):
            return None
        caller = self.session.caller_location()
        return caller if self.is_user_location(caller) else None

    def _closes_function(self, loc: StopLocation) -> bool:
        """``loc`` is the closing-brace line of its function (the frame returns next)."""
        span = self.source.function_span(loc.func, loc.line)
        return span is not None and span.end_line == loc.line

    @staticmethod
    def _is_caller_of_main(loc: StopLocation | None) -> bool:
        """The C runtime frame ``main`` returns to, named or (stripped libc) unnamed."""
        if loc is None:
            return False
        if loc.func in RUNTIME_CALLERS_OF_MAIN:
            return True
        return loc.func in UNNAMED_FRAMES and loc.line <= 0

    def _end(self, stop: StopEvent | None) -> bool:
        self.termination = stop
        self.location = None
        return False
