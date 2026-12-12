"""Recording windows: run natively to the start bound, then trace as usual.

:class:`WindowRunner` drives the debugger around the recorded part of a trace. The
start bound is a temporary breakpoint whose ignore count skips the first ``hit - 1``
arrivals; until it fires the program runs natively under the session deadline only
(:meth:`~tracelab.gdb.session.GdbSession.continue_until`), not the per-step timeout.

Sentinels — breakpoints whose ignore count never runs out — sit on every
:func:`~tracelab.analysis.retention_lines.retention_lines` line during that run, so
the opening stop knows whether a line that may hand memory to a library ran unseen.
"""

from __future__ import annotations

from typing import Any

from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.retention_lines import retention_lines
from tracelab.contracts.protocol import WindowBound
from tracelab.gdb.errors import GdbProcessError, TraceAbort
from tracelab.gdb.mi_transport import MiResult
from tracelab.gdb.session import GdbSession, StopEvent, StopLocation

NEVER_STOP = 2_147_483_647
"""Ignore count of a sentinel: GDB counts its hits but never stops on it."""


class InvalidWindow(TraceAbort):
    """A window bound names a line with no code at or after it in the source."""

    error_type = "InvalidWindow"


def _bkpt(result: MiResult) -> dict[str, Any]:
    bkpt = result.payload.get("bkpt")
    return bkpt if isinstance(bkpt, dict) else {}


def _bkpt_line(bkpt: dict[str, Any]) -> int:
    """The line GDB put a breakpoint on (moved past lines without code)."""
    line = bkpt.get("line")
    if line is None:  # several locations (mi3): the first one's line
        locations = bkpt.get("locations")
        if isinstance(locations, list) and locations and isinstance(locations[0], dict):
            line = locations[0].get("line")
    return _count(line)


def _count(value: object) -> int:
    try:
        return int(str(value))
    except ValueError:
        return 0


class WindowRunner:
    def __init__(self, session: GdbSession, source: CSourceIndex, source_name: str) -> None:
        self.session = session
        self.source = source
        self.source_name = source_name
        self.start_line: int | None = None
        """The resolved line of the start bound, once armed."""
        self._start_bkpt: str | None = None
        self.stop_line: int | None = None
        """The resolved line of the stop bound, once armed."""
        self._stop_hit = 1
        self._stop_seen = 0
        self._sentinels: dict[str, tuple[int, int]] = {}
        """Sentinel breakpoint number -> (the retention line it watches, its resolved line)."""

    # ------------------------------------------------------------------ start
    def arm(self, start: WindowBound, here: StopEvent) -> int:
        """Break on the ``start.hit``-th arrival at ``start.line``; returns the resolved line.

        ``here`` is the stop the program waits at (the top of ``main``): when it already
        is the resolved line, that arrival counts as the first hit.
        """
        bkpt = self._insert(f"-t -i {start.hit - 1}", start.line, "starts")
        line = _bkpt_line(bkpt)
        number = str(bkpt.get("number", ""))
        location = here.location
        if location is not None and location.line == line:
            if start.hit == 1:
                self.session.command(f"-break-delete {number}")
                number = ""
            else:
                self.session.command(f"-break-after {number} {start.hit - 2}")
        self._start_bkpt = number or None
        self.start_line = line
        return line

    def _insert(self, flags: str, line: int, bound: str) -> dict[str, Any]:
        """Insert a breakpoint on ``line`` of the source; :class:`InvalidWindow` when the
        line is past the source or has no code at or after it."""
        if line > self.source.line_count:
            raise InvalidWindow(
                f"the recording window {bound} on line {line}, "
                f"past the end of the program ({self.source.line_count} lines)"
            )
        result = self.session.command(f"-break-insert {flags} {self.source_name}:{line}")
        bkpt = _bkpt(result)
        resolved = _bkpt_line(bkpt)
        if not result.ok or resolved <= 0 or resolved > self.source.line_count:
            raise InvalidWindow(
                f"the recording window {bound} on line {line}, which has no code at or after it"
            )
        return bkpt

    # ------------------------------------------------------------------ stop
    def arm_stop(self, stop: WindowBound) -> int:
        """Resolve the stop bound's line (a disabled breakpoint, deleted at once)."""
        bkpt = self._insert("-d", stop.line, "stops")
        self.session.command(f"-break-delete {bkpt.get('number', '')}")
        self.stop_line = _bkpt_line(bkpt)
        self._stop_hit = stop.hit
        return self.stop_line

    def stop_reached(self, location: StopLocation) -> bool:
        """Count a recorded stop; ``True`` on the stop bound's ``hit``-th one (inclusive)."""
        if self.stop_line is None or location.line != self.stop_line:
            return False
        self._stop_seen += 1
        return self._stop_seen >= self._stop_hit

    def finish_to_main_return(self, depth: int) -> StopEvent:
        """After the stop bound, at stack depth ``depth``: finish every frame natively up to
        and including ``main``. The returned stop is where ``main`` returned to, or the
        exit, crash or error that came first."""
        waiting = f"main did not return after the recording window stopped on line {self.stop_line}"
        # GDB ends backtraces at main, where "finish" is "not meaningful in the outermost
        # frame"; nothing is recorded any more, so the setting stays on.
        self.session.command("-gdb-set backtrace past-main on")
        stop = StopEvent(reason="error", error="no frame to finish")
        for _ in range(depth + 1):
            stop = self.session.continue_until("-exec-finish", waiting)
            if stop.terminal or stop.reason == "error":
                break
        return stop

    def watch_retention(self) -> None:
        """Count the hits of every line that may hand memory to a library unseen."""
        lines = sorted(retention_lines(self.source))
        commands = [f"-break-insert -i {NEVER_STOP} {self.source_name}:{n}" for n in lines]
        for line, result in zip(lines, self.session.commands(commands), strict=True):
            bkpt = _bkpt(result)
            number = bkpt.get("number")
            if result.ok and number is not None:  # a line with no code after it: nothing runs
                self._sentinels[str(number)] = (line, _bkpt_line(bkpt))

    def fast_forward(self, here: StopEvent) -> StopEvent:
        """Run natively to the start bound (``here`` when the program already is there)."""
        if self.start_line is None:
            raise RuntimeError("fast_forward() before arm()")
        if self._start_bkpt is None:
            return here
        return self.session.continue_until(
            "-exec-continue",
            f"the recording window's start line {self.start_line} was not reached",
        )

    def sentinel_hits(self) -> frozenset[int]:
        """Retention lines that ran during the fast-forward; the sentinels are deleted."""
        if not self._sentinels:
            return frozenset()
        result = self.session.command("-break-info")
        table = result.payload.get("BreakpointTable") if result.ok else None
        body = table.get("body") if isinstance(table, dict) else None
        if not isinstance(body, list):
            raise GdbProcessError(f"-break-info failed: {result.error_message or 'no table'}")
        hits: set[int] = set()
        for bkpt in body:
            watched = (
                self._sentinels.get(str(bkpt.get("number"))) if isinstance(bkpt, dict) else None
            )
            if watched is None:
                continue
            line, resolved = watched
            # The arrival that opened the window hit a sentinel on the start line too.
            opening = 1 if resolved == self.start_line and self._start_bkpt is not None else 0
            if _count(bkpt.get("times")) > opening:
                hits.add(line)
        self.session.command(f"-break-delete {' '.join(self._sentinels)}")
        self._sentinels = {}
        return frozenset(hits)
