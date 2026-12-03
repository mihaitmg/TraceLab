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

        into = self.mode == "into" and self.source.has_user_call(origin.line)
        command = "-exec-step" if into else "-exec-next"
        stop = self.session.execute(command)
        after_finish = False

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
            if loc is None or loc.func in SYSTEM_ENTRY_FUNCTIONS:
                return self._end(None)
            if self.is_user_location(loc):
                if after_finish and loc.func == origin.func and loc.line == origin.line:
                    stop = self.session.execute(command)
                    after_finish = False
                    continue
                self.location = loc
                self.steps += 1
                return True
            stop = self.session.execute("-exec-finish")
            after_finish = True
        return self._end(None)

    def _end(self, stop: StopEvent | None) -> bool:
        self.termination = stop
        self.location = None
        return False
