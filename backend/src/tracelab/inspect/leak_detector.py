"""Live leak detection: one verdict per stop on whether every tracked heap block is reachable.

Each stop is judged from the evidence its inspection passes already read (see
:mod:`tracelab.inspect.leak_evidence`). Only when some tracked live block stays
unreached does the pass go back to the debugger, with **one**
``read_memory_many`` batch: the globals/statics region ``[&__data_start, &_end)``
(E4) plus every opaque block whose raw words are not cached (E5). The layout
probe and ``sizeof`` measurements are memoised setup, sent lazily in one
``evaluate_many`` on the first candidate step that needs them, so a step whose
typed evidence reaches every block sends nothing at all.

A verdict needs an exact ledger (else ``untracked``), an untruncated crawl (else
``truncated``) and no stack aggregate hiding a pointer, a scan within budget and no
reached container whose words nobody could read (else ``inconclusive``). Blocks still
unreached after that are lost: each is marked leaked once, attributed to the line that
dropped the last reference, or to the caller's call line when the leaf returned.
"""

from __future__ import annotations

import logging
import re
import sys
from collections.abc import Collection, Mapping
from dataclasses import dataclass

from tracelab.analysis.context import StopContext
from tracelab.analysis.heap_effects import may_mutate_heap
from tracelab.contracts.snapshot import (
    ExitBlock,
    ExitBlockState,
    GraphEdge,
    GraphNode,
    HeapExitReport,
    HeapStats,
    LeakCheck,
    LeakSite,
    MemoryWarning,
)
from tracelab.gdb.errors import TraceAbort
from tracelab.gdb.frames import FrameSnapshot
from tracelab.heap.lifecycle import UNKNOWN_BLOCK_TYPE, BlockState, HeapBlock
from tracelab.heap.reachability import BlockIndex, leak_kinds, reach, words_of
from tracelab.inspect.classifier import path_root
from tracelab.inspect.context import Inspectors, StepFrame
from tracelab.inspect.crawl_state import CrawlResult
from tracelab.inspect.inferior_layout import (
    LAYOUT_EXPRS,
    InferiorLayout,
    layout_from,
    scalar_int,
)
from tracelab.inspect.leak_evidence import (
    Evidence,
    RawWordCache,
    StopEvidence,
    address_of,
    block_index,
    collect_evidence,
    crawl_holders,
    decoded_by_start,
    live_blocks,
    unreadable_container_reached,
)

logger = logging.getLogger(__name__)

_RETURN_RE = re.compile(r"\breturn\b")

Verdict = tuple[LeakCheck, list[MemoryWarning], list[str]]


@dataclass(frozen=True, slots=True)
class PreviousStop:
    frame: FrameSnapshot
    ctx: StopContext


@dataclass(frozen=True, slots=True)
class LeakReport:
    warnings: list[MemoryWarning]
    stats: HeapStats
    newly_leaked: list[str]
    """Addresses of the blocks this step proved lost."""


def _sizeof_expr(type_name: str) -> str:
    return f"sizeof({type_name})"


def _loss_site(step: StepFrame, previous: PreviousStop | None) -> tuple[int, str]:
    """The line (and function) that dropped the last reference to a block lost on ``step``.

    The line executed since the previous stop, in that stop's function; when the
    previous leaf returned (its stack is no prefix of the current one), the call-site
    line of the deepest surviving common frame, as recorded at the previous stop.
    """
    if previous is None:
        return step.ctx.line, step.ctx.func
    before, now = previous.ctx.call_stack, step.ctx.call_stack
    fallback = previous.ctx.line, previous.ctx.func
    if now[: len(before)] == before:
        return fallback
    common = 0
    for old, new in zip(before, now, strict=False):
        if old != new:
            break
        common += 1
    if common == 0:
        return fallback
    survivor = common - 1
    scope = next((c for c in previous.frame.callers if c.depth == survivor), None)
    if scope is None or scope.line is None:
        return fallback
    return scope.line, before[survivor]


class LeakDetector:
    def __init__(self, ins: Inspectors) -> None:
        self.ins = ins
        self._cache = RawWordCache()
        self._user_functions = ins.source.defined_functions
        self._probed = False
        self._layout: InferiorLayout | None = None
        self._type_sizes: dict[str, int] = {}
        self._measured: set[str] = set()
        self._last: StopEvidence | None = None
        """The last stop with a crawl: the exit report reuses its decoded words."""

    # ------------------------------------------------------------------ per step
    def judge(
        self, stop: StopEvidence, step: StepFrame, previous: PreviousStop | None
    ) -> LeakReport:
        try:
            check, warnings, leaked = self._judge(stop, step, previous)
        except TraceAbort:
            raise
        except Exception:
            logger.debug("leak pass failed at step %s", step.step, exc_info=True)
            self._cache.invalidate_all()
            return LeakReport([], self.ins.heap.stats("inconclusive"), [])
        return LeakReport(warnings, self.ins.heap.stats(check), leaked)

    def _judge(self, stop: StopEvidence, step: StepFrame, previous: PreviousStop | None) -> Verdict:
        heap = self.ins.heap
        self._maintain_cache(step, previous)
        crawl = stop.crawl
        if crawl is not None:
            self._last = stop
        if not heap.exact:
            return "untracked", [], []
        if crawl is None or crawl.truncated:
            return "truncated", [], []

        live = live_blocks(heap)
        index = block_index(live)
        evidence = collect_evidence(stop, self.ins, index, self._type_sizes)
        if evidence.hidden_stack_pointer:
            return "inconclusive", [], []
        first = reach(index, evidence.roots.keys(), self._contents(evidence, live))
        if first.reached >= live.keys():
            self._prove(first.reached, evidence, crawl, index=index, live=live, step=step.step)
            return "complete", [], []

        # A candidate step: confirm with the globals and the opaque blocks' raw words.
        layout, measured = self._prepare(crawl, live)
        if layout is None:
            return "inconclusive", [], []
        if measured:
            evidence = collect_evidence(stop, self.ins, index, self._type_sizes)
        stale = {
            start: live[start].size or 0
            for start in evidence.opaque
            if live[start].size and self._cache.get(start) is None
        }
        raw = self._read_raw(layout, stale)
        if raw is None:
            return "inconclusive", [], []
        data_words, fresh = raw
        for start, words in fresh.items():
            self._cache.put(start, words)

        contents = self._contents(evidence, live)
        roots = [*evidence.roots, *data_words]
        second = reach(index, roots, contents)
        lost = sorted(live.keys() - second.reached)
        if lost:
            touched = set(roots).union(*(contents[start] for start in second.reached))
            if unreadable_container_reached(
                crawl, heap, index, layout.data_end, touched=touched, reached=second.reached
            ):
                return "inconclusive", [], []
        verdicts = self._verdicts(lost, index, contents, live=live, step=step, previous=previous)
        # Only now, with every read and decision done, does the ledger change.
        self._prove(second.reached, evidence, crawl, index=index, live=live, step=step.step)
        for start, site, _ in verdicts:
            heap.mark_leaked(live[start].address, site)
            self._cache.forget(start)
        return "complete", [w for _, _, w in verdicts], [live[s].address for s, _, _ in verdicts]

    def _maintain_cache(self, step: StepFrame, previous: PreviousStop | None) -> None:
        """Drop raw words that the line just executed may have made stale."""
        if previous is None or self._heap_may_have_changed(step.ctx, previous.ctx):
            self._cache.invalidate_all()
        if not len(self._cache):
            return
        for block in self.ins.heap.blocks():
            if block.state is not BlockState.ALLOCATED:
                start = address_of(block.address)
                if start is not None:
                    self._cache.forget(start)

    def _heap_may_have_changed(self, now: StopContext, before: StopContext) -> bool:
        """Conservative: frame names alone cannot tell a returned leaf from a fresh call."""
        if now.call_stack != before.call_stack:
            return True
        source = self.ins.source
        text = source.clean_line(before.line)
        if _RETURN_RE.search(text):
            return True
        if may_mutate_heap(text, self._user_functions, self.ins.trace_mode):
            return True
        span = source.function_span(before.func, before.line)
        return span is not None and span.end_line == before.line

    def _contents(self, evidence: Evidence, live: Mapping[int, HeapBlock]) -> dict[int, list[int]]:
        """Decoded words plus cached raw words of every tracked live block."""
        return {
            start: [*evidence.contents.get(start, ()), *(self._cache.get(start) or ())]
            for start in live
        }

    def _prepare(
        self, crawl: CrawlResult | None, live: Mapping[int, HeapBlock]
    ) -> tuple[InferiorLayout | None, bool]:
        """Probe the layout and measure unmeasured crawled types, in one batch, once each.

        Returns the layout (``None``: the probe failed) and whether new sizes arrived.
        """
        if self._probed and self._layout is None:
            return None, False
        decoded = decoded_by_start(crawl)
        pending = sorted(
            {
                block.type
                for start, block in live.items()
                if block.type
                and block.type != UNKNOWN_BLOCK_TYPE
                and block.type not in self._measured
                and (entry := decoded.get(start)) is not None
                and entry.complete
            }
        )
        exprs = [*([] if self._probed else LAYOUT_EXPRS), *map(_sizeof_expr, pending)]
        if not exprs:
            return self._layout, False
        values = self.ins.evaluator.evaluate_many(exprs)
        if not self._probed:
            self._layout = layout_from(values)
            self._probed = True
        for type_name in pending:
            self._measured.add(type_name)
            size = scalar_int(values.get(_sizeof_expr(type_name)))
            if size is not None and size > 0:
                self._type_sizes[type_name] = size
        return self._layout, bool(pending)

    def _read_raw(
        self, layout: InferiorLayout, blocks: Mapping[int, int]
    ) -> tuple[list[int], dict[int, list[int]]] | None:
        """One batch: the data region's words and each ``start -> size`` block's words.

        ``None`` (nothing read) over ``leak_scan_max_bytes``, and when any range fails.
        """
        data = (layout.data_start, layout.data_end - layout.data_start)
        ranges = [data, *sorted(blocks.items())]
        if sum(size for _, size in ranges) > self.ins.settings.leak_scan_max_bytes:
            return None
        replies = self.ins.evaluator.read_memory_many(ranges)
        chunks = [replies.get(r) for r in ranges]
        words: list[list[int]] = []
        for (start, _), chunk in zip(ranges, chunks, strict=True):
            if chunk is None:
                return None
            words.append(words_of(chunk, start, layout.word_size, sys.byteorder))
        return words[0], {start: w for (start, _), w in zip(ranges[1:], words[1:], strict=True)}

    def _prove(
        self,
        reached: Collection[int],
        evidence: Evidence,
        crawl: CrawlResult,
        *,
        index: BlockIndex,
        live: Mapping[int, HeapBlock],
        step: int,
    ) -> None:
        """Reached blocks were reachable at ``step``, held by the crawl path or root seen."""
        holders = crawl_holders(crawl)
        direct: dict[int, str] = {}
        for word, label in evidence.roots.items():
            hit = index.owner(word)
            if hit is not None:
                direct.setdefault(hit[0], label)
        for start in reached:
            block = live[start]
            block.last_reachable_step = step
            holder = holders.get(start) or direct.get(start)
            if holder:
                block.holder = holder

    def _verdicts(
        self,
        lost: list[int],
        index: BlockIndex,
        contents: Mapping[int, list[int]],
        *,
        live: Mapping[int, HeapBlock],
        step: StepFrame,
        previous: PreviousStop | None,
    ) -> list[tuple[int, LeakSite, MemoryWarning]]:
        """The leak site and warning of each lost block (nothing is marked yet)."""
        if not lost:
            return []
        kinds = leak_kinds(lost, index, contents)
        line, function = _loss_site(step, previous)
        verdicts: list[tuple[int, LeakSite, MemoryWarning]] = []
        for start in lost:
            block, kind = live[start], kinds[start]
            holder = block.holder
            site = LeakSite(line=line, function=function, step=step.step, kind=kind, holder=holder)
            warning = MemoryWarning(
                kind="leak",
                line=line,
                function=function,
                expression=holder or f"block {block.address}",
                pointer=path_root(holder) if holder else "",
                address=block.address,
                allocation=block.allocation,
                leak_kind=kind,
                last_reachable_step=block.last_reachable_step,
            )
            verdicts.append((start, site, warning))
        return verdicts

    # ------------------------------------------------------------------ end of trace
    def exit_report(self) -> HeapExitReport | None:
        """Categorise the tracked blocks alive when ``main`` returned (``None``: inexact).

        Roots are the globals and statics only; contents are the last stop's decoded
        words plus fresh raw words of every block they do not cover completely.
        """
        heap = self.ins.heap
        if not heap.exact:
            return None
        live = live_blocks(heap)
        index = block_index(live)
        crawl = self._last.crawl if self._last is not None else None
        layout, _ = self._prepare(crawl, live)
        if layout is None:
            return None
        contents: dict[int, list[int]] = {}
        opaque: Collection[int] = live.keys()
        if self._last is not None:
            evidence = collect_evidence(self._last, self.ins, index, self._type_sizes)
            contents, opaque = evidence.contents, evidence.opaque
        raw = self._read_raw(layout, {s: live[s].size or 0 for s in opaque if live[s].size})
        if raw is None:
            return None
        data_words, fresh = raw
        merged = {s: [*contents.get(s, ()), *fresh.get(s, ())] for s in live}
        result = reach(index, data_words, merged)

        def state_of(start: int) -> ExitBlockState:
            if start in result.start_reached:
                return "still_reachable"
            return "possibly_lost" if start in result.reached else "lost"

        states = [(block, state_of(start)) for start, block in live.items()]
        states += [(block, "lost") for block in heap.leaked_blocks()]
        blocks = [
            ExitBlock(address=b.address, size=b.size, allocation=b.allocation, state=state)
            for b, state in sorted(states, key=lambda item: address_of(item[0].address) or 0)
            if b.size is not None and b.allocation is not None
        ]

        def total(state: ExitBlockState) -> tuple[int, int]:
            sizes = [b.size for b in blocks if b.state == state]
            return sum(sizes), len(sizes)

        (kept, kept_n), (maybe, maybe_n) = total("still_reachable"), total("possibly_lost")
        lost, lost_n = total("lost")
        return HeapExitReport(
            still_reachable_bytes=kept,
            still_reachable_blocks=kept_n,
            possibly_lost_bytes=maybe,
            possibly_lost_blocks=maybe_n,
            lost_bytes=lost,
            lost_blocks=lost_n,
            blocks=blocks,
        )

    def leaked_graph(self) -> tuple[list[GraphNode], list[GraphEdge]]:
        """Cards of the newest ``max_leaked_cards`` typed leaked blocks, replayed from the
        ledger without reading memory, and the edges among them."""
        typed = [
            b for b in self.ins.heap.leaked_blocks() if b.type and b.type != UNKNOWN_BLOCK_TYPE
        ]
        typed.sort(key=lambda b: b.leak.step if b.leak is not None else 0, reverse=True)
        shown = typed[: self.ins.settings.max_leaked_cards]
        ids = {b.address for b in shown}
        nodes = [
            GraphNode(
                id=b.address,
                type=b.type,
                c_type=b.type,
                label=b.label or b.type.removeprefix("struct "),
                status="leaked",
                fields=dict(b.fields),
                is_active=False,
                self_ref_order=list(b.self_ref_order),
                allocation=b.allocation,
                leak=b.leak,
            )
            for b in shown
        ]
        edges = [e.model_copy() for b in shown for e in b.edges if e.target in ids]
        return nodes, edges
