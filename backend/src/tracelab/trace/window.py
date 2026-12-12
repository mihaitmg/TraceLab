"""Recording windows: run natively to the start bound, then trace as usual.

:class:`WindowRunner` drives the debugger around the recorded part of a trace. The
start bound is a temporary breakpoint whose ignore count skips the first ``hit - 1``
arrivals; until it fires the program runs natively under the session deadline only
(:meth:`~tracelab.gdb.session.GdbSession.continue_until`), not the per-step timeout.

Sentinels — breakpoints whose ignore count never runs out — sit on every
:func:`~tracelab.analysis.retention_lines.retention_lines` line during that run, and
again during the native tail after the stop bound, so the opening stop and the exit
report know whether a line that may hand memory to a library ran unseen.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.retention_lines import retention_lines
from tracelab.contracts.protocol import WindowBound
from tracelab.gdb.errors import GdbProcessError, TraceAbort
from tracelab.gdb.mi_transport import MiResult
from tracelab.gdb.session import GdbSession, StopEvent, StopLocation

logger = logging.getLogger(__name__)

UNFINISHED_REASONS = frozenset({"error", "signal-received", "breakpoint-hit", "watchpoint-trigger"})
"""Stops that interrupt a finish rather than complete it."""
NEVER_STOP = 2_147_483_647
"""Ignore count of a sentinel: GDB counts its hits but never stops on it."""


class InvalidWindow(TraceAbort):
    """A window bound names a line with no code at or after it in the source."""

    error_type = "InvalidWindow"


@dataclass(frozen=True, slots=True)
class TailEnd:
    """How the native run after a window's stop bound ended."""

    stop: StopEvent
    main_returned: bool
    """``main`` itself returned and the process is alive in the C runtime."""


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


def _finished(stop: StopEvent) -> bool:
    """A ``-exec-finish`` completed (an exit, crash, error or other stop interrupted it)."""
    if stop.terminal:
        return False
    # A finish out of a frame without symbols stops with no reason at all.
    if stop.reason in UNFINISHED_REASONS:
        logger.warning(
            "the recording window's tail stopped (%s): %s",
            stop.reason,
            stop.error or stop.signal_name or "no detail",
        )
        return False
    return True


def _table_body(result: MiResult) -> list[Any]:
    """The entries of a ``-break-info`` reply; :class:`GdbProcessError` without a table."""
    table = result.payload.get("BreakpointTable") if result.ok else None
    body = table.get("body") if isinstance(table, dict) else None
    if not isinstance(body, list):
        raise GdbProcessError(f"-break-info failed: {result.error_message or 'no table'}")
    return body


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
        self._main_line: int | None = None
        """The line the program waited on at ``main`` when the start bound was armed."""
        self.stop_line: int | None = None
        """The resolved line of the stop bound, once armed."""
        self._stop_bkpt: str | None = None
        self._stop_hit = 1
        self._stop_seen = 0
        """Hits of the stop line the counter missed (the arrival at ``main``)."""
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
        self._main_line = location.line if location is not None else None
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
    def arm_stop(self, stop: WindowBound, here: StopLocation | None) -> int:
        """Count every hit of the stop bound's line from now on; returns the resolved line.

        A breakpoint that never stops counts the hits, as the start bound's does, so both
        bounds share one meaning: GDB breakpoint hits since the program started, whether
        they ran natively or were stepped. ``here`` is the stop at the top of ``main``:
        on the resolved line, that arrival is the first hit.
        """
        bkpt = self._insert(f"-i {NEVER_STOP}", stop.line, "stops")
        self.stop_line = _bkpt_line(bkpt)
        self._stop_bkpt = str(bkpt.get("number", ""))
        self._stop_hit = stop.hit
        self._stop_seen = 1 if here is not None and here.line == self.stop_line else 0
        return self.stop_line

    def stop_reached(self, location: StopLocation) -> bool:
        """``True`` at a recorded stop on the stop line once its ``hit``-th hit ran
        (inclusive); the counter is deleted then."""
        if self.stop_line is None or self._stop_bkpt is None or location.line != self.stop_line:
            return False
        if self._stop_seen + self._hits(self._stop_bkpt) < self._stop_hit:
            return False
        self.session.command(f"-break-delete {self._stop_bkpt}")
        self._stop_bkpt = None
        return True

    def _hits(self, number: str) -> int:
        result = self.session.command(f"-break-info {number}")
        for bkpt in _table_body(result):
            if isinstance(bkpt, dict) and str(bkpt.get("number")) == number:
                return _count(bkpt.get("times"))
        raise GdbProcessError(f"-break-info {number} did not list the window's stop counter")

    def finish_to_main_return(self, here: StopLocation) -> TailEnd:
        """After the stop bound, stopped at ``here``: finish every frame natively up to
        and including ``main``.

        Library frames count too (a stop inside a callback ``qsort`` calls), and one
        finish may leave several of them (inline frames), so frames are not counted:
        frames are finished until the program stops in ``main`` as the outermost frame,
        and only the finish issued from there is ``main`` returning. The stack depth
        bounds the finishes. An exit, crash, error or unexpected stop on the way ends the
        tail with ``main_returned`` false.
        """
        waiting = f"main did not return after the recording window stopped on line {self.stop_line}"
        location: StopLocation | None = here
        stop = StopEvent(reason="error", error="no frame to finish")
        for _ in range(self._stack_depth()):
            # Backtraces end at main (past-main is off), so depth 1 is main itself.
            if self._is_main(location) and self._stack_depth() == 1:
                # GDB refuses to finish the outermost frame; nothing is recorded any
                # more, so the setting stays on.
                self.session.command("-gdb-set backtrace past-main on")
                stop = self.session.continue_until("-exec-finish", waiting)
                return TailEnd(stop, main_returned=_finished(stop))
            stop = self.session.continue_until("-exec-finish", waiting)
            if not _finished(stop):
                return TailEnd(stop, main_returned=False)
            location = stop.location
        logger.warning("the recording window's tail never reached main's return (at %s)", location)
        return TailEnd(stop, main_returned=False)

    def _stack_depth(self) -> int:
        result = self.session.command("-stack-info-depth")
        depth = _count(result.payload.get("depth")) if result.ok else 0
        if depth <= 0:
            raise GdbProcessError(
                f"-stack-info-depth failed: {result.error_message or result.payload}"
            )
        return depth

    def _is_main(self, location: StopLocation | None) -> bool:
        return (
            location is not None and location.func == "main" and location.file == self.source_name
        )

    def watch_retention(self) -> None:
        """Count the hits of every line that may hand memory to a library unseen."""
        lines = sorted(self._retention_lines())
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
        stop = self.session.continue_until(
            "-exec-continue",
            f"the recording window's start line {self.start_line} was not reached",
        )
        if stop.reason == "error" and not stop.terminal:
            # Not an unreached start: GDB could not run the program there.
            raise GdbProcessError(
                f"the run to the recording window's start line {self.start_line} failed: "
                f"{stop.error or 'no detail'}"
            )
        return stop

    def _retention_lines(self) -> frozenset[int]:
        return frozenset(retention_lines(self.source))

    def retention_among(self, lines: Iterable[int | None]) -> frozenset[int]:
        """The retention lines among ``lines``: at the stop bound, the lines suspended on
        the call stack finish natively in the tail, and resuming from a line's own
        breakpoint address counts no sentinel hit."""
        return self._retention_lines() & {line for line in lines if line is not None}

    def sentinel_hits(self, *, opening: bool = True) -> frozenset[int]:
        """Retention lines that ran since :meth:`watch_retention`; the sentinels are
        deleted. ``opening``: the run was the fast-forward to the start bound (not the
        tail after the stop bound)."""
        if not self._sentinels:
            return frozenset()
        hits: set[int] = set()
        for bkpt in _table_body(self.session.command("-break-info")):
            watched = (
                self._sentinels.get(str(bkpt.get("number"))) if isinstance(bkpt, dict) else None
            )
            if watched is None:
                continue
            line, resolved = watched
            ran = _count(bkpt.get("times"))
            if opening and self._start_bkpt is not None:  # ran natively to the start
                # The arrival at main was already there when the sentinel was set: it
                # ran unseen. The arrival that opened the window has not run yet.
                ran += (resolved == self._main_line) - (resolved == self.start_line)
            if ran > 0:
                hits.add(line)
        self.session.command(f"-break-delete {' '.join(self._sentinels)}")
        self._sentinels = {}
        return frozenset(hits)
