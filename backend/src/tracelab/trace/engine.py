"""Synchronous trace engine: compile, launch GDB, step, inspect, emit events.

:meth:`TraceEngine.run` is a generator of wire events. Closing it early (the
client went away) unwinds the ``with`` blocks, which kill GDB and the inferior
and delete the per-session workspace.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Generator
from pathlib import Path

from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.scope_filter import ScopeFilter
from tracelab.config import Settings
from tracelab.contracts.protocol import TraceMode
from tracelab.contracts.snapshot import (
    CompileErrorEvent,
    CompletedEvent,
    ErrorEvent,
    HeapExitReport,
    TraceEvent,
)
from tracelab.dwarf.symbols import DwarfSymbolLines
from tracelab.dwarf.type_resolver import TypeResolver
from tracelab.gdb.errors import TraceAbort, TraceCancelled
from tracelab.gdb.evaluator import ExpressionEvaluator
from tracelab.gdb.frames import FrameInspector
from tracelab.gdb.session import GdbSession, StopEvent
from tracelab.gdb.stepper import Stepper
from tracelab.inspect.context import Evaluator
from tracelab.inspect.snapshot_builder import SnapshotBuilder, build_inspectors
from tracelab.sandbox.compiler import SOURCE_NAME, compile_c
from tracelab.sandbox.workspace import session_workspace

logger = logging.getLogger(__name__)

EvaluatorFactory = Callable[[GdbSession], Evaluator]


def _ptype_query(session: GdbSession) -> Callable[[str], str]:
    def query(type_name: str) -> str:
        return "".join(session.console(f"ptype {type_name}"))

    return query


def _completion(
    steps: int, stop: StopEvent | None, output: str, *, heap_exit: HeapExitReport | None = None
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
    )


def _exit_report(builder: SnapshotBuilder) -> HeapExitReport | None:
    """The exit heap report, or ``None`` (logged) when building it failed."""
    try:
        return builder.exit_report()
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
        self, code: str, stdin: str | None = None, mode: TraceMode = "into"
    ) -> Generator[TraceEvent]:
        with session_workspace(self.settings.workspace_root) as workdir:
            compiled = compile_c(code, workdir, self.settings)
            if not compiled.ok:
                yield CompileErrorEvent(stderr=compiled.diagnostics)
                return
            stdin_path: Path | None = None
            if stdin:
                stdin_path = workdir / "stdin.txt"
                stdin_path.write_text(stdin, encoding="utf-8")
            yield from self._trace(code, compiled.binary_path, stdin_path, mode)

    def _trace(
        self, code: str, binary: Path, stdin_path: Path | None, mode: TraceMode
    ) -> Generator[TraceEvent]:
        settings = self.settings
        source = CSourceIndex(code)
        session = GdbSession(
            binary, settings, stdin_path=stdin_path, cancel_event=self.cancel_event
        )
        self.session = session
        scopes = ScopeFilter(source, DwarfSymbolLines(session))
        frames = FrameInspector(session, source, scopes, SOURCE_NAME)
        stepper = Stepper(
            session,
            source,
            scopes,
            source_name=SOURCE_NAME,
            mode=mode,
            max_steps=settings.max_steps,
        )
        inspectors = build_inspectors(
            settings,
            source,
            scopes,
            self.evaluator_factory(session),
            TypeResolver(_ptype_query(session)),
            mode=mode,
        )
        builder = SnapshotBuilder(inspectors)

        steps = 0
        with session:
            try:
                alive = stepper.begin(session.start())
                prev_line: int | None = None
                while alive and stepper.location is not None:
                    location = stepper.location
                    frame = frames.collect(location)
                    steps += 1
                    yield builder.build(
                        frame,
                        location,
                        step=steps,
                        source_file=SOURCE_NAME,
                        prev_line=prev_line,
                        stdout_delta=session.take_program_output(),
                        transit=stepper.transit,
                    )
                    builder.record_pending_accesses()
                    builder.record_pending_frees(location.line, steps + 1)
                    prev_line = location.line
                    alive = stepper.step(frame.depth)
                    if stepper.unseen is not None:
                        builder.mark_inexact(stepper.unseen)
                final = stepper.termination
                # Only while main has returned and the process is still alive.
                heap_exit = _exit_report(builder) if stepper.returned_from_main else None
                if final is None or not final.terminal:
                    final = session.run_to_exit()
                output = session.take_program_output()
                yield _completion(steps, final, output, heap_exit=heap_exit)
            except TraceCancelled:
                return
            except TraceAbort as exc:
                yield ErrorEvent(error_type=exc.error_type, detail=str(exc))
            except Exception as exc:
                logger.exception("trace failed")
                yield ErrorEvent(error_type="InternalTracerError", detail=str(exc))
