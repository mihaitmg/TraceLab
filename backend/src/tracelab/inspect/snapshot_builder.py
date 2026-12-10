"""Assemble one :class:`ExecutionSnapshot` by running the inspection passes in order.

1. resolve the allocations captured on the line just executed;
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
from tracelab.analysis.heap_effects import calls_through_expression, count_calls
from tracelab.analysis.index_cursors import IndexCursorAnalyzer
from tracelab.analysis.matrix_access import MatrixAccessResolver
from tracelab.analysis.memory_access import analyze_line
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
from tracelab.heap.address_space import extract_hex_address, is_valid_heap_or_data_address
from tracelab.heap.lifecycle import HeapLedger
from tracelab.inspect.allocation_tracker import AllocationTracker
from tracelab.inspect.arrays import ArrayInspector
from tracelab.inspect.classifier import ClassifiedFrame, FrameClassifier, path_root
from tracelab.inspect.context import Evaluator, Inspectors, StepFrame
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
    mode: TraceMode = "into",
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
    )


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
        self.allocations = AllocationTracker(ins)
        self.leaks = LeakDetector(ins)
        self._last_stop: tuple[FrameSnapshot, StopContext] | None = None

    # ------------------------------------------------------------------ access tracking
    def record_pending_accesses(self) -> None:
        """Before stepping over the line of the last snapshot: judge its memory accesses.

        Runs before :meth:`record_pending_frees` so the line's own ``free()`` calls do
        not affect the accesses it makes first; the verdicts are reported by the next
        snapshot, once the line has executed.
        """
        if self._last_stop is None:
            return
        frame, ctx = self._last_stop
        self._mark_unobservable_effects(ctx.line)
        self._guard(lambda: self.safety.prepare(frame, ctx), None)
        allocations = analyze_line(self.ins.source.clean_line(ctx.line)).allocations
        self.allocations.capture(frame, ctx, allocations)

    def _mark_unobservable_effects(self, line: int) -> None:
        """The ledger stops claiming exactness when ``line`` may free or move blocks unseen."""
        ins = self.ins
        text = ins.source.clean_line(line)
        if ins.trace_mode == "over" and ins.source.has_user_call(line):
            ins.heap.mark_inexact(f"over mode stepped over a user call at line {line}")
        if calls_through_expression(text):
            ins.heap.mark_inexact(f"call through an expression at line {line}")
        seen = sum(1 for a in analyze_line(text).allocations if a.kind == "realloc")
        if count_calls(text, "realloc") > seen:
            ins.heap.mark_inexact(f"realloc result not captured at line {line}")
        if count_calls(text, "free") > len(ins.source.free_exprs(line)):
            ins.heap.mark_inexact(f"free() argument not recognised at line {line}")

    # ------------------------------------------------------------------ free tracking
    def record_pending_frees(self, line: int, next_step: int) -> None:
        """Before stepping over ``line``: remember which blocks its ``free()`` calls release.

        Must run while the program is still stopped *before* the free, because the
        pointer expression is evaluated now; the block is shown ``[FREED]`` on
        snapshot ``next_step``.
        """
        exprs = self.ins.source.free_exprs(line)
        if not exprs:
            return
        try:
            values = self.ins.evaluator.evaluate_many(exprs)
        except TraceAbort:
            raise
        except Exception:
            logger.warning("cannot evaluate free() arguments at line %s", line, exc_info=True)
            self.ins.heap.mark_inexact(f"free() argument not evaluated: {', '.join(exprs)}")
            return
        for expr, raw in values.items():
            if raw is None:
                self.ins.heap.mark_inexact(f"free() argument not evaluated: {expr}")
                continue
            addr = extract_hex_address(raw)
            if addr and is_valid_heap_or_data_address(addr):
                self.ins.heap.mark_freed(addr, next_step, freed_by=expr)
                self.ins.bounds.forget(addr)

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
    ) -> ExecutionSnapshot:
        """One snapshot; ``transit`` is ``(callee, value)`` still in flight (see
        :attr:`~tracelab.gdb.stepper.Stepper.transit`)."""
        ctx = StopContext(func=location.func, line=location.line, call_stack=frame.call_stack)
        prev_text = self.ins.source.clean_line(prev_line) if prev_line else ""
        step_frame = StepFrame(ctx=ctx, step=step, prev_line_text=prev_text)
        previous = PreviousStop(*self._last_stop) if self._last_stop is not None else None
        self._last_stop = (frame, ctx)

        self._guard(lambda: self.allocations.resolve(frame, step), None)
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

        evidence = StopEvidence(frame, classified, inspected, crawl, transit)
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

    def mark_inexact(self, reason: str) -> None:
        """Code ran that the trace could not observe: no leak verdict from now on."""
        self.ins.heap.mark_inexact(reason)

    def exit_report(self) -> HeapExitReport | None:
        """The heap report of the blocks alive when ``main`` returned (``None``: unknown)."""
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
        linear: dict[str, list[Scalar]] = {
            a.name: [e for e in a.elements if not isinstance(e, CompoundElement)]
            for a in arrays
            if a.kind == "array" and not a.is_compound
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
