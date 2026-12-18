"""Synchronous trace engine: compile, launch GDB, step, inspect, emit events.

:meth:`TraceEngine.run` is a generator of wire events. Closing it early (the
client went away) unwinds the ``with`` blocks, which kill GDB and the inferior
and delete the per-session workspace.
"""

from __future__ import annotations

import contextlib
import logging
import threading
from collections.abc import Callable, Generator
from pathlib import Path

from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.scope_filter import ScopeFilter
from tracelab.config import Settings
from tracelab.contracts.protocol import RecordingWindow, TraceMode, WindowBound
from tracelab.contracts.snapshot import (
    CompileErrorEvent,
    CompletedEvent,
    ErrorEvent,
    HeapExitReport,
    TraceEvent,
    WindowOpening,
    WindowOutcome,
)
from tracelab.dwarf.symbols import DwarfSymbolLines
from tracelab.dwarf.type_resolver import TypeResolver
from tracelab.gdb.errors import TraceAbort, TraceCancelled
from tracelab.gdb.evaluator import ExpressionEvaluator
from tracelab.gdb.extension import ExtensionCommandError
from tracelab.gdb.frames import FrameInspector
from tracelab.gdb.line_table import LineTable, load_line_table
from tracelab.gdb.session import GdbSession, StopEvent, StopLocation
from tracelab.gdb.stepper import Stepper
from tracelab.heap.journal import JournalReader, SpillError, SpillSource, create_journal
from tracelab.inspect.context import Evaluator
from tracelab.inspect.snapshot_builder import SnapshotBuilder, build_inspectors
from tracelab.sandbox.alloc_shim import JOURNAL_ENV, JOURNAL_NAME
from tracelab.sandbox.compiler import SOURCE_NAME, compile_c
from tracelab.sandbox.workspace import session_workspace
from tracelab.trace.window import WindowRunner

logger = logging.getLogger(__name__)

EvaluatorFactory = Callable[[GdbSession], Evaluator]


def _ptype_query(session: GdbSession) -> Callable[[str], str]:
    def query(type_name: str) -> str:
        return "".join(session.console(f"ptype {type_name}"))

    return query


def _line_lookup(session: GdbSession) -> Callable[[int], int | None]:
    """Return address -> source line, loading the line table on first use."""
    table: LineTable | None = None

    def lookup(address: int) -> int | None:
        nonlocal table
        if table is None:
            table = load_line_table(session, SOURCE_NAME)
        return table.line_for_return_address(address)

    return lookup


def _completion(
    steps: int,
    stop: StopEvent | None,
    output: str,
    *,
    heap_exit: HeapExitReport | None = None,
    window: WindowOutcome | None = None,
) -> CompletedEvent:
    signal = None
    exit_code = None
    if stop is None or stop.crashed:
        heap_exit = None  # a timeout or a crash after main returned: no clean exit
    if stop is not None:
        exit_code = stop.exit_code
        if stop.crashed:
            signal = stop.signal_name or "SIGNAL"
    return CompletedEvent(
        total_steps=steps,
        exit_code=exit_code,
        signal=signal,
        stdout_delta=output or None,
        heap_exit=heap_exit,
        window=window,
    )


def _exit_report(
    builder: SnapshotBuilder, step: int, *, after_tail: bool = False
) -> HeapExitReport | None:
    """The exit heap report, or ``None`` (logged) when building it failed."""
    try:
        return builder.exit_report(step, after_tail=after_tail)
    except TraceAbort:
        raise
    except Exception:
        logger.warning("exit heap report failed", exc_info=True)
        return None


class TraceEngine:
    def __init__(
        self,
        settings: Settings,
        *,
        cancel_event: threading.Event | None = None,
        evaluator_factory: EvaluatorFactory = ExpressionEvaluator,
    ) -> None:
        self.settings = settings
        self.cancel_event = cancel_event or threading.Event()
        self.evaluator_factory = evaluator_factory
        self.session: GdbSession | None = None
        """The live debugger session (exposed for process-hygiene checks)."""

    def run(
        self,
        code: str,
        stdin: str | None = None,
        mode: TraceMode = "into",
        window: RecordingWindow | None = None,
    ) -> Generator[TraceEvent]:
        """The run's wire events. Every failure ends it with one :class:`ErrorEvent`, sent
        after the session and its workspace are gone; a cancelled run just stops."""
        try:
            yield from self._run(code, stdin, mode, window)
        except TraceCancelled:
            return
        except TraceAbort as exc:
            yield ErrorEvent(error_type=exc.error_type, detail=str(exc))
        except Exception as exc:
            # The exception text may name sandbox paths: it stays in the server log.
            logger.exception("trace failed")
            yield ErrorEvent(
                error_type="InternalTracerError",
                detail=f"Internal tracer error ({type(exc).__name__}).",
            )

    def _run(
        self,
        code: str,
        stdin: str | None,
        mode: TraceMode,
        window: RecordingWindow | None,
    ) -> Generator[TraceEvent]:
        with session_workspace(self.settings.workspace_root) as workdir:
            source = CSourceIndex(code)
            compiled = compile_c(
                code,
                workdir,
                self.settings,
                instrument=True,
                source=source,
                cancel_event=self.cancel_event,
            )
            if compiled.cancelled:
                return
            if not compiled.ok:
                yield CompileErrorEvent(stderr=compiled.diagnostics)
                return
            stdin_path: Path | None = None
            if stdin:
                stdin_path = workdir / "stdin.txt"
                stdin_path.write_text(stdin, encoding="utf-8")
            journal_path: Path | None = None
            if compiled.instrumented:
                journal_path = workdir / JOURNAL_NAME
                create_journal(journal_path, self.settings.alloc_journal_capacity)
            yield from self._trace(
                source, compiled.binary_path, stdin_path, mode, journal_path, window
            )

    def _trace(  # noqa: PLR0917 - one call site, every argument is the run's own
        self,
        source: CSourceIndex,
        binary: Path,
        stdin_path: Path | None,
        mode: TraceMode,
        journal_path: Path | None,
        window: RecordingWindow | None,
    ) -> Generator[TraceEvent]:
        settings = self.settings
        # Entered as soon as it exists: a failure while wiring the inspectors below must
        # still close the session's pty and selector.
        with contextlib.ExitStack() as stack:
            session = stack.enter_context(
                GdbSession(
                    binary,
                    settings,
                    stdin_path=stdin_path,
                    cancel_event=self.cancel_event,
                    environment={JOURNAL_ENV: str(journal_path)} if journal_path else None,
                    spill_journal=journal_path is not None,
                )
            )
            self.session = session
            scopes = ScopeFilter(source, DwarfSymbolLines(session))
            frames = FrameInspector(
                session,
                source,
                scopes,
                SOURCE_NAME,
                max_frames=settings.max_stack_frames,
            )
            stepper = Stepper(
                session,
                source,
                scopes,
                source_name=SOURCE_NAME,
                mode=mode,
                max_steps=settings.max_steps,
            )
            reader = (
                JournalReader(journal_path, spill=_spill_source(session))
                if journal_path is not None
                else None
            )
            inspectors = build_inspectors(
                settings,
                source,
                scopes,
                self.evaluator_factory(session),
                TypeResolver(_ptype_query(session)),
                mode=mode,
                extension=session.extension,
                journal=reader,
                lines=_line_lookup(session),
            )
            builder = SnapshotBuilder(inspectors)

            steps = 0
            # The reader opens the journal here, before session.start() runs any user code:
            # the program may replace the file at its path later.
            if reader is not None:
                stack.enter_context(reader)
            alive = stepper.begin(session.start())
            runner = WindowRunner(session, source, SOURCE_NAME) if window else None
            opening: WindowOpening | None = None
            ran_before: frozenset[int] = frozenset()
            if runner is not None and window is not None and alive:
                if window.stop is not None:
                    runner.arm_stop(window.stop, stepper.location)
                if window.start is not None:
                    opening, ran_before, alive = self._fast_forward(runner, window.start, stepper)
            # Where the window's stop bound was reached: the rest runs natively.
            tail_from: StopLocation | None = None
            prev_line: int | None = None
            while alive and stepper.location is not None:
                location = stepper.location
                frame = frames.collect(location, opening=opening is not None and not steps)
                if opening is not None and not steps:
                    builder.open_window(frame, ran_before, threads=session.threads_spawned)
                elif not steps and session.threads_spawned:
                    # A constructor started it: what it holds no scan reads.
                    builder.hide_roots("a thread started before main")
                steps += 1
                snapshot = builder.build(
                    frame,
                    location,
                    step=steps,
                    source_file=SOURCE_NAME,
                    prev_line=prev_line,
                    stdout_delta=session.take_program_output(),
                    transit=stepper.transit,
                    returned=stepper.returned,
                )
                if steps == 1:
                    snapshot.window = opening
                yield snapshot
                if runner is not None and runner.stop_reached(location):
                    tail_from = location
                    break
                builder.record_pending_accesses()
                prev_line = location.line
                alive = stepper.step(frame.depth)
                if session.threads_spawned:
                    # Backstop for spawns no stepped line shows (``over`` mode, a library).
                    builder.hide_roots(f"a thread started while stepping line {prev_line}")
            heap_exit: HeapExitReport | None = None
            if runner is not None and tail_from is not None:
                # Every line suspended on the stack finishes natively: count it as run.
                suspended = runner.retention_among(
                    [tail_from.line, *(caller.line for caller in frame.callers)]
                )
                runner.watch_retention()
                tail = runner.finish_to_main_return(tail_from)
                final: StopEvent | None = tail.stop
                if not tail.stop.terminal:
                    builder.close_window(
                        suspended | runner.sentinel_hits(opening=False),
                        threads=session.threads_spawned,
                    )
                # Only while main has returned and the process is still alive.
                if tail.main_returned:
                    heap_exit = _exit_report(builder, steps + 1, after_tail=True)
            else:
                final = stepper.termination
                if stepper.returned_from_main:
                    heap_exit = _exit_report(builder, steps + 1)
            if final is None or not final.terminal:
                final = session.run_to_exit()
            output = session.take_program_output(final=True)
            outcome = None
            if window is not None:
                reached = tail_from is not None
                outcome = WindowOutcome(
                    start_reached=steps > 0,
                    stop_reached=reached,
                    stop_line=runner.stop_line if runner is not None and reached else None,
                    tail_fast_forwarded=reached,
                )
            yield _completion(steps, final, output, heap_exit=heap_exit, window=outcome)

    @staticmethod
    def _fast_forward(
        runner: WindowRunner, start: WindowBound, stepper: Stepper
    ) -> tuple[WindowOpening | None, frozenset[int], bool]:
        """Run natively to the window's start: ``(opening, retention lines that ran,
        alive)``; no opening when the program ended first."""
        if stepper.location is None:
            raise ValueError("the program must be stopped at main")
        here = stepper.session.last_stop
        if here is None:
            raise ValueError("the session has not stopped yet")
        line = runner.arm(start, here)
        runner.watch_retention()
        stop = runner.fast_forward(here)
        if stop.terminal or not stepper.begin(stop):
            return None, frozenset(), False
        return WindowOpening(start_line=line, hit=start.hit), runner.sentinel_hits(), True


def _spill_source(session: GdbSession) -> SpillSource:
    """Journal laps the GDB extension spilled, as the reader asks for them.

    The lap counter is in memory the program can write, so a spill that cannot be had
    (never armed, or rejected by the extension) makes the journal corrupt: a
    :class:`SpillError`, never an aborted trace.
    """

    def fetch(from_lap: int) -> tuple[bytes, ...]:
        if not session.journal_armed:
            raise SpillError("the journal spill is not armed, yet its lap counter moved")
        try:
            spill = session.extension.journal_spill(from_lap)
        except ExtensionCommandError as exc:
            raise SpillError(str(exc)) from exc
        if spill.error is not None:
            raise SpillError(spill.error)
        return spill.laps

    return fetch
