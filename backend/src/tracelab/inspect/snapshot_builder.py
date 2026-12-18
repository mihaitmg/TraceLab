"""Assemble one :class:`ExecutionSnapshot` by running the inspection passes in order.

1. replay the allocator journal (allocations, frees, reallocs since the last stop);
2. classify frame variables (null-guarded, scope-filtered);
3. read struct tables, arrays and matrices;
4. crawl the struct pointer graph through the heap ledger;
5. judge leaks against the previous stop, tag the lost blocks and add the leaked cards;
6. project the logical graph and resolve value origins;
7. report the memory-safety verdicts on the line just executed and tag unsafe locals.

Each pass is isolated: an exception inside one pass drops only that pass's output (a
failed leak pass reports ``leak_check = "inconclusive"``).
:class:`~tracelab.gdb.errors.TraceAbort` (cancel, timeout, dead debugger) always
propagates so the session ends promptly.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Collection, Sequence

from tracelab.analysis.buffer_bounds import BufferBoundsInferer
from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.context import StopContext
from tracelab.analysis.index_cursors import IndexCursorAnalyzer
from tracelab.analysis.matrix_access import MatrixAccessResolver
from tracelab.analysis.scope_filter import ScopeFilter
from tracelab.analysis.value_origins import find_origin_candidates, resolve_value_origins
from tracelab.config import Settings
from tracelab.contracts.protocol import TraceMode
from tracelab.contracts.snapshot import (
    ArraySnapshot,
    CallerFrame,
    CompoundElement,
    ExecutionSnapshot,
    GraphEdge,
    GraphNode,
    GraphSnapshot,
    HeapExitReport,
    LogicalGraphPayload,
    Scalar,
    StackFrames,
    ValueOrigin,
)
from tracelab.dwarf.type_resolver import TypeResolver
from tracelab.gdb.errors import TraceAbort
from tracelab.gdb.frames import FrameSnapshot
from tracelab.gdb.session import StopLocation
from tracelab.heap.lifecycle import HeapLedger
from tracelab.inspect.allocation_journal import AllocationJournal
from tracelab.inspect.arrays import ArrayInspector
from tracelab.inspect.classifier import ClassifiedFrame, FrameClassifier, path_root
from tracelab.inspect.context import (
    Evaluator,
    Inspectors,
    JournalSource,
    StepFrame,
    StructCrawler,
    no_line,
)
from tracelab.inspect.exactness_gate import ExactnessGate
from tracelab.inspect.leak_detector import LeakDetector, LeakReport, PreviousStop
from tracelab.inspect.leak_evidence import StopEvidence
from tracelab.inspect.logical_graph import LogicalGraphBuilder, split_leaked
from tracelab.inspect.memory_safety import MemorySafetyMonitor, SafetyReport
from tracelab.inspect.pointer_crawler import PointerCrawler

logger = logging.getLogger(__name__)


def build_inspectors(
    settings: Settings,
    source: CSourceIndex,
    scopes: ScopeFilter,
    evaluator: Evaluator,
    types: TypeResolver,
    *,
    extension: StructCrawler,
    mode: TraceMode = "into",
    journal: JournalSource | None = None,
    lines: Callable[[int], int | None] = no_line,
) -> Inspectors:
    cursors = IndexCursorAnalyzer(source)
    return Inspectors(
        settings=settings,
        source=source,
        scopes=scopes,
        evaluator=evaluator,
        types=types,
        heap=HeapLedger(),
        cursors=cursors,
        bounds=BufferBoundsInferer(
            source,
            cursors,
            max_struct_buffer_elements=settings.max_struct_buffer_elements,
            max_array_elements=settings.max_array_elements,
        ),
        matrices=MatrixAccessResolver(source, scopes, cursors),
        trace_mode=mode,
        extension=extension,
        journal=journal,
        lines=lines,
    )


def _surviving_level(previous: Sequence[str], current: Sequence[str]) -> int:
    """Depth of the deepest frame both stops share: the code run since the previous stop
    (after any return) ran there, and that frame is mid-line while the stop is deeper."""
    shared = 0
    for before, now in zip(previous, current, strict=False):
        if before != now:
            break
        shared += 1
    return shared - 1


def merge_leaked_cards(
    graph: GraphSnapshot,
    newly_leaked: Collection[str],
    cards: Sequence[GraphNode],
    card_edges: Sequence[GraphEdge],
) -> None:
    """Show lost blocks as leaked cards, in place.

    A crawled block this step proved lost (or one the ledger already holds leaked) is
    replaced by its ledger card, or re-tagged ``leaked`` when the card is not among the
    newest shown. Cards and card edges not already drawn are appended.
    """
    by_id = {card.id: card for card in cards}
    leaked = set(newly_leaked) | by_id.keys()
    drawn: set[str] = set()
    for i, node in enumerate(graph.nodes):
        drawn.add(node.id)
        if node.id in leaked:
            graph.nodes[i] = by_id.get(node.id) or node.model_copy(
                update={"status": "leaked", "is_active": False}
            )
    graph.nodes.extend(card for card in cards if card.id not in drawn)
    present = {(e.source, e.target, e.label) for e in graph.edges}
    graph.edges.extend(e for e in card_edges if (e.source, e.target, e.label) not in present)


class SnapshotBuilder:
    def __init__(self, ins: Inspectors) -> None:
        self.ins = ins
        self.classifier = FrameClassifier(ins)
        self.arrays = ArrayInspector(ins)
        self.crawler = PointerCrawler(ins)
        self.logical = LogicalGraphBuilder(ins)
        self.safety = MemorySafetyMonitor(ins)
        self.allocations = AllocationJournal(ins)
        self.leaks = LeakDetector(ins)
        self.gate = ExactnessGate(ins)
        self._last_stop: tuple[FrameSnapshot, StopContext] | None = None
        self._in_flight: list[tuple[int, str, str]] = []
        self._provisional: tuple[int, ...] = ()
        """Blocks alive when a recording window opened below ``main``."""

    # ------------------------------------------------------------------ access tracking
    def record_pending_accesses(self) -> None:
        """Before stepping over the line of the last snapshot: judge its memory accesses.

        The verdicts are reported by the next snapshot, once the line has executed.
        """
        if self._last_stop is None:
            return
        frame, ctx = self._last_stop
        self.gate.check(ctx.line, frame)
        self._guard(lambda: self.safety.prepare(frame, ctx), None)

    # ------------------------------------------------------------------ snapshot
    def build(
        self,
        frame: FrameSnapshot,
        location: StopLocation,
        *,
        step: int,
        source_file: str,
        prev_line: int | None = None,
        stdout_delta: str | None = None,
        transit: tuple[str, str] | None = None,
        returned: Sequence[tuple[int, str, str]] = (),
    ) -> ExecutionSnapshot:
        """One snapshot; ``transit`` is ``(callee, value)`` still in flight and ``returned``
        the values user callees returned during the last step (see
        :attr:`~tracelab.gdb.stepper.Stepper.transit` and ``returned``)."""
        ctx = StopContext(func=location.func, line=location.line, call_stack=frame.call_stack)
        step_frame = StepFrame(ctx=ctx, step=step)
        previous = PreviousStop(*self._last_stop) if self._last_stop is not None else None
        level = _surviving_level(previous.frame.call_stack if previous else (), frame.call_stack)
        self._last_stop = (frame, ctx)

        # Not guarded: a failed replay would leave the ledger silently behind the heap.
        span = self.ins.source.function_span(location.func, location.line)
        closing = span is not None and span.end_line == location.line
        self.allocations.apply(frame, step, prev_line, closing=closing)
        # Blocks a library call allocated on a line that then stepped into a user call
        # (``both(strdup(x), make(y))``) sit in that frame's temporaries only.
        pending = (
            [(level, frame.call_stack[level], hex(a)) for a in self.allocations.allocated]
            if 0 <= level < frame.depth
            else []
        )
        # Kept while the frame each value returned into is still mid-line (deeper stop).
        self._in_flight = [r for r in (*self._in_flight, *returned, *pending) if r[0] < frame.depth]
        if frame.depth == 0:
            self._provisional = ()  # main is the leaf: every suspended line completed
        self.gate.settle(frame, self.allocations.allocated, [v for _, _, v in returned])
        classified = self._guard(lambda: self.classifier.classify(frame, step_frame), None)
        if classified is None:
            classified = ClassifiedFrame()
        arrays: list[ArraySnapshot] = self._guard(
            lambda: self.arrays.inspect(classified, step_frame), []
        )
        inspected = list(arrays)

        graph = GraphSnapshot()
        crawl = self._guard(lambda: self.crawler.crawl(classified, step_frame), None)
        if crawl is not None:
            graph = crawl.graph
            for embedded in crawl.embedded_arrays:
                # A buffer reached through a struct belongs to the nearest frame
                # holding the root of its access path (``g`` in ``g->adj``).
                level = classified.root_levels.get(path_root(embedded.name), 0)
                embedded.frame_depth = max(0, ctx.depth - level)
                arrays.append(embedded)

        evidence = StopEvidence(
            frame,
            classified,
            inspected,
            crawl,
            transit,
            self.allocations.returning,
            tuple((callee, value) for _, callee, value in self._in_flight),
            self._provisional,
        )
        leaks = self._guard(lambda: self.leaks.judge(evidence, step_frame, previous), None)
        if leaks is None:
            leaks = LeakReport([], self.ins.heap.stats("inconclusive"), [])
        no_cards: tuple[list[GraphNode], list[GraphEdge]] = ([], [])
        cards, card_edges = self._guard(self.leaks.leaked_graph, no_cards)
        merge_leaked_cards(graph, leaks.newly_leaked, cards, card_edges)

        logical: LogicalGraphPayload | None = None
        projection = self._guard(
            lambda: self.logical.build(graph, arrays, classified, step_frame), None
        )
        if projection is not None:
            logical = projection.payload
            graph = self._with_projection(graph, projection.physical_fallback, logical)
        graph.logical_graph = logical

        no_origins: dict[str, ValueOrigin] = {}
        origins = self._guard(lambda: self._value_origins(classified, arrays, ctx), no_origins)
        # After the crawl: it may have found tcache metadata in a block freed out of sight.
        safety = self._guard(lambda: self.safety.observe(frame, ctx), SafetyReport())
        return ExecutionSnapshot(
            step=step,
            line=location.line,
            source_file=source_file,
            call_stack=list(frame.call_stack),
            arrays=arrays,
            graph=graph,
            logical_graph=logical,
            stack_frames=StackFrames(
                locals=classified.locals,
                hazards={k: v for k, v in safety.leaf.items() if k in classified.locals},
                callers=[
                    CallerFrame(
                        depth=c.depth,
                        function=c.func,
                        line=c.line,
                        locals=c.locals,
                        hazards={
                            k: v
                            for k, v in safety.callers.get(c.depth, {}).items()
                            if k in c.locals
                        },
                    )
                    for c in classified.callers
                ],
            ),
            value_origins=origins,
            memory_warnings=[*safety.warnings, *leaks.warnings],
            heap=leaks.stats,
            stdout_delta=stdout_delta or None,
        )

    def open_window(
        self, frame: FrameSnapshot, ran_lines: Collection[int], *, threads: bool = False
    ) -> None:
        """At a recording window's first stop, before it is built: replay everything the
        program did before it as step 0 and close the gaps no stop saw.

        ``ran_lines`` are retention lines that ran out of sight (see
        :meth:`ExactnessGate.ran_unseen`); ``threads``: a thread started. Frames
        below ``main`` are suspended mid-line, so a pre-window block may sit in their
        temporaries only (``both(strdup(x), make(y))``): every block alive now stays a
        provisional root until a stop returns to ``main``: kept alive, never proven
        reachable that way. A block a real root proves, or a later block at its address,
        is judged like any block of the window (see
        :func:`~tracelab.heap.lifecycle.before_window`).
        """
        self.allocations.apply(frame, 0, None)
        self.allocations.allocated = ()  # pre-window blocks are covered below
        self.gate.ran_unseen(ran_lines, "before the window")
        if threads:
            self.hide_roots("a thread started before the window")
        if frame.depth > 0:
            self._provisional = tuple(int(b.address, 16) for b in self.ins.heap.tracked_live())

    def close_window(self, ran_lines: Collection[int], *, threads: bool = False) -> None:
        """After the native tail that follows a window's stop bound, before the exit
        report: retention lines that ran in it (``ran_lines``) and a thread started in
        it leave what libc or another stack holds unknown, never "lost"."""
        self.gate.ran_unseen(ran_lines, "after the window")
        if threads:
            self.hide_roots("a thread started after the window")

    def hide_roots(self, reason: str) -> None:
        """Pointers may now live where no scan reads: no leak verdict from now on."""
        self.ins.heap.hide_roots(reason)

    def exit_report(self, step: int, *, after_tail: bool = False) -> HeapExitReport | None:
        """The heap report of the blocks alive when ``main`` returned (``None``: unknown).

        The journal is drained first: frees on the last lines stepped are only seen now.
        ``after_tail``: the program ran natively past the last stop (a recording window's
        stop), so nothing that stop decoded is reused.
        """
        if after_tail:
            self.leaks.forget_last_stop()
        self.allocations.drain(step)
        return self.leaks.exit_report()

    @staticmethod
    def _with_projection(
        graph: GraphSnapshot,
        fallback: GraphSnapshot | None,
        logical: LogicalGraphPayload,
    ) -> GraphSnapshot:
        """The memory cards to draw once the logical projection is known.

        Leaked cards never count as memory to draw: they are kept on top of whatever
        the live mesh is replaced with.
        """
        live, leaked = split_leaked(graph)
        if not live.edges and fallback is not None:
            replacement = fallback
        elif not live.nodes and logical.is_forest:
            # Only when there is no memory card to draw: a table of self-rooted
            # blocks has no physical edges, yet its cards (every field) must stay.
            replacement = GraphSnapshot(nodes=list(logical.nodes), edges=list(logical.edges))
        else:
            return graph
        replacement.nodes.extend(leaked.nodes)
        replacement.edges.extend(leaked.edges)
        return replacement

    def _value_origins(
        self, frame: ClassifiedFrame, arrays: list[ArraySnapshot], ctx: StopContext
    ) -> dict[str, ValueOrigin]:
        body = self.ins.source.function_body(ctx.func, ctx.line)
        candidates = find_origin_candidates(body) if body else {}
        if not candidates:
            return {}
        # The loads are the leaf body's, so only the leaf's arrays can be their source: a
        # caller's array of the same name must not shadow the leaf's.
        linear: dict[str, list[Scalar]] = {
            a.name: [e for e in a.elements if not isinstance(e, CompoundElement)]
            for a in arrays
            if a.kind == "array" and not a.is_compound and a.frame_depth == ctx.depth
        }
        scalars: dict[str, Scalar] = {
            k: v for k, v in frame.locals.items() if isinstance(v, int | float)
        }
        return resolve_value_origins(candidates, scalars, linear, self.ins.evaluator.evaluate_int)

    @staticmethod
    def _guard[T](fn: Callable[[], T], fallback: T) -> T:
        try:
            return fn()
        except TraceAbort:
            raise
        except Exception:
            logger.debug("inspection pass failed", exc_info=True)
            return fallback
