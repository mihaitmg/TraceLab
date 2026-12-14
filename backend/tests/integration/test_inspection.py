"""End-to-end inspection on real compiled C fixtures (gcc + gdb)."""

from __future__ import annotations

import json
import os
import re
import struct
import sys
import threading
import time
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

import pytest

from tracelab.analysis.c_source import CSourceIndex
from tracelab.config import Settings
from tracelab.contracts.snapshot import (
    ArraySnapshot,
    CompileErrorEvent,
    CompletedEvent,
    ExecutionSnapshot,
    GraphNode,
    TraceEvent,
)
from tracelab.gdb.evaluator import ExpressionEvaluator
from tracelab.gdb.mi_transport import MiTransport
from tracelab.gdb.session import GdbSession
from tracelab.inspect.classifier import ClassifiedFrame, display_name
from tracelab.inspect.context import StepFrame
from tracelab.inspect.crawl_state import CrawlResult
from tracelab.inspect.inferior_layout import InferiorLayout, probe_layout
from tracelab.inspect.pointer_crawler import PointerCrawler
from tracelab.sandbox.alloc_shim import SHIM_CACHE_DIR
from tracelab.trace.engine import TraceEngine

from .conftest import fixture_source

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("no_leftovers")]

# A cast of an address below the first page, e.g. ``*((struct N *)0x0)``.
_LOW_DEREF_RE = re.compile(r"\*\s*\(\s*\([^()]*\*\s*\)\s*\(?\s*0x0*[0-9a-fA-F]{1,3}\s*\)?\s*\)")

# Wall-clock ceilings of the 24-node AVL trace (about 2,500 stops). It takes 5-6 s
# on a developer machine, with or without branch coverage; a virtualised CI runner
# under coverage needed 11 s for its former 1,950 stops. A real regression (per-step
# sleeps such as pygdbmi's 200 ms polling, or one GDB round trip per expression) costs
# minutes.
AVL_TRACE_BUDGET_SEC = 20.0
AVL_TRACE_BUDGET_SLOW_SEC = 25.0
"""On a CI runner (``CI`` set) or under a coverage tracer."""


def _slow_environment() -> bool:
    """CI runner, or a line tracer / coverage monitor slowing every Python call."""
    if os.environ.get("CI"):
        return True
    return (
        sys.gettrace() is not None
        or sys.monitoring.get_tool(sys.monitoring.COVERAGE_ID) is not None
    )


def avl_trace_budget() -> float:
    return AVL_TRACE_BUDGET_SLOW_SEC if _slow_environment() else AVL_TRACE_BUDGET_SEC


class RecordingEvaluator(ExpressionEvaluator):
    def __init__(self, session: GdbSession) -> None:
        super().__init__(session)
        self.sent: list[str] = []
        self.failed: list[str] = []
        self.memory_reads: list[tuple[int, int]] = []

    def evaluate_many(self, exprs: Iterable[str]) -> dict[str, str | None]:
        ordered = list(exprs)
        results = super().evaluate_many(ordered)
        self.sent.extend(ordered)
        self.failed.extend(e for e, v in results.items() if v is None)
        return results

    def read_memory_many(
        self, ranges: Sequence[tuple[int, int]]
    ) -> dict[tuple[int, int], bytes | None]:
        self.memory_reads.extend(ranges)
        return super().read_memory_many(ranges)


@dataclass
class Trace:
    events: list[TraceEvent]
    elapsed: float
    evaluators: list[RecordingEvaluator] = field(default_factory=list)

    @property
    def snapshots(self) -> list[ExecutionSnapshot]:
        return [e for e in self.events if isinstance(e, ExecutionSnapshot)]

    @property
    def completed(self) -> CompletedEvent:
        last = self.events[-1]
        assert isinstance(last, CompletedEvent), last
        return last

    @property
    def stdout(self) -> str:
        parts = [s.stdout_delta or "" for s in self.snapshots]
        return "".join(parts) + (self.completed.stdout_delta or "")


def trace(name: str, settings: Settings) -> Trace:
    evaluators: list[RecordingEvaluator] = []

    def factory(session: GdbSession) -> RecordingEvaluator:
        evaluator = RecordingEvaluator(session)
        evaluators.append(evaluator)
        return evaluator

    engine = TraceEngine(settings, evaluator_factory=factory)
    started = time.monotonic()
    events = list(engine.run(fixture_source(name)))
    return Trace(events, time.monotonic() - started, evaluators)


def array(snap: ExecutionSnapshot, name: str) -> ArraySnapshot | None:
    return next((a for a in snap.arrays if a.name == name), None)


def live_nodes(snap: ExecutionSnapshot) -> list[GraphNode]:
    return [n for n in snap.graph.nodes if not n.is_freed]


def logical_edges(snap: ExecutionSnapshot) -> set[tuple[str, str, str]]:
    graph = snap.logical_graph
    return {(e.source, e.target, e.label) for e in graph.edges} if graph else set()


def links(snap: ExecutionSnapshot) -> set[tuple[str, str, str]]:
    """Logical edges between two different vertices."""
    return {(s, t, label) for s, t, label in logical_edges(snap) if s != t}


def self_loops(snap: ExecutionSnapshot) -> set[tuple[str, str]]:
    return {(s, label) for s, t, label in logical_edges(snap) if s == t}


def vertex(snap: ExecutionSnapshot, index: int) -> GraphNode:
    assert snap.logical_graph is not None
    return next(n for n in snap.logical_graph.nodes if n.id == f"vertex-{index}")


# --------------------------------------------------------------------------- AVL
def test_avl_24_node_trace_is_fast_and_never_dereferences_null(settings: Settings) -> None:
    run = trace("avl_rotations.c", settings)
    assert run.completed.exit_code == 0
    assert len(run.snapshots) > 1000
    budget = avl_trace_budget()
    assert run.elapsed < budget, f"24-node AVL trace took {run.elapsed:.1f}s (budget {budget}s)"

    # ``AVLNode *T2 = x->right;`` holding NULL is shown as a local and never crawled.
    null_t2 = [s for s in run.snapshots if s.stack_frames.locals.get("T2") == "0x0"]
    assert null_t2
    for snap in null_t2:
        assert all(n.id != "0x0" for n in snap.graph.nodes)
    (evaluator,) = run.evaluators
    assert not [e for e in evaluator.sent if _LOW_DEREF_RE.search(e)]
    assert not [e for e in evaluator.failed if e.startswith("*((")]
    # Typed evidence reaches every tracked node: the leak pass never reads raw memory.
    assert evaluator.memory_reads == []
    assert [
        (s.step, s.heap and s.heap.leak_check)
        for s in run.snapshots
        if s.heap is None or s.heap.leak_check != "complete"
    ] == []
    assert [w for s in run.snapshots for w in s.memory_warnings if w.kind == "leak"] == []
    # The allocator journal reports sizes and frees: no allocation size or free() argument
    # is ever evaluated (M14 sent one per allocating or freeing line).
    source = CSourceIndex(fixture_source("avl_rotations.c"))
    freed = {e for n in range(1, source.line_count + 1) for e in source.free_exprs(n)}
    assert freed
    assert not [e for e in evaluator.sent if "sizeof" in e or e in freed]


def test_journal_trace_addresses_are_deterministic(settings: Settings) -> None:
    def node_ids() -> list[list[str]]:
        run = trace("journal_realloc.c", settings)
        return [sorted(n.id for n in s.graph.nodes) for s in run.snapshots]

    first = node_ids()
    assert any(first)
    assert node_ids() == first


def test_avl_tree_shape_follows_rotations(settings: Settings) -> None:
    run = trace("avl_rotations.c", settings)
    assert "root=20 height=6\n" in run.stdout

    full = [s for s in run.snapshots if s.call_stack == ["main"] and len(live_nodes(s)) == 24]
    assert full, "the complete 24-node tree is never shown"
    tree = full[-1]
    assert len(tree.graph.edges) == 23
    incoming = Counter(e.target for e in tree.graph.edges)
    roots = [n for n in tree.graph.nodes if n.id not in incoming]
    assert len(roots) == 1
    assert roots[0].fields["key"] == 20
    assert roots[0].pointers == ["root"]
    assert {e.label for e in tree.graph.edges} == {"left", "right"}
    assert all(n.self_ref_order == ["left", "right"] for n in tree.graph.nodes)
    assert max(incoming.values()) == 1

    # After free_tree(root) the stale root pointer dangles over freed blocks.
    final = run.snapshots[-1]
    dangling = [n for n in final.graph.nodes if n.pointers == ["root"]]
    assert dangling
    assert dangling[0].is_freed
    assert dangling[0].is_dangling


# --------------------------------------------------------------------------- graphs
def test_dijkstra_logical_edges_use_real_field_names(settings: Settings) -> None:
    run = trace("dijkstra.c", settings)
    assert "dist3=8\n" in run.stdout

    edges = set().union(*(logical_edges(s) for s in run.snapshots))
    assert ("vertex-2", "vertex-1", "weight: 2") in edges  # convergent edge 2 -> 1
    assert ("vertex-0", "vertex-1", "weight: 4") in edges
    assert all(re.fullmatch(r"weight: \d+", label) for _, _, label in edges)
    assert all(src != dst for src, dst, _ in edges)

    physical = {e.label for s in run.snapshots for e in s.graph.edges}
    assert {"adj[0]", "adj[1]", "adj[2]", "next"} <= physical

    active = [
        e
        for s in run.snapshots
        if s.logical_graph
        for e in s.logical_graph.edges
        if e.is_active_edge
    ]
    assert active
    assert any(e.active_metric_label for e in active)

    dists = [a.elements for s in run.snapshots if (a := array(s, "dist")) is not None]
    assert any("∞" in d for d in dists)  # INT_MAX sentinels render as infinity
    assert dists[-1] == [0, 3, 1, 8]
    labelled = [
        n.label
        for s in run.snapshots
        if s.logical_graph and array(s, "dist") is not None
        for n in s.logical_graph.nodes
    ]
    assert any(label.startswith("Node 3 (dist: ") for label in labelled)


def test_dsu_parent_array_projects_an_index_forest(settings: Settings) -> None:
    run = trace("dsu_array.c", settings)
    final = run.snapshots[-1]
    parent = array(final, "parent")
    assert parent is not None
    assert parent.elements == [0, 0, 0, 2, 4, 4]
    assert final.logical_graph is not None
    assert final.logical_graph.is_forest
    assert logical_edges(final) == {
        ("vertex-0", "vertex-0", "parent"),  # roots: parent[i] == i
        ("vertex-4", "vertex-4", "parent"),
        ("vertex-1", "vertex-0", "parent"),
        ("vertex-2", "vertex-0", "parent"),
        ("vertex-3", "vertex-2", "parent"),
        ("vertex-5", "vertex-4", "parent"),
    }
    # With no struct pointers the physical view falls back to index cards.
    assert {n.type for n in final.graph.nodes} == {"IndexNode"}
    assert all(e.source != e.target for e in final.graph.edges)


def test_dsu_node_table_projects_a_direct_vertex_forest(settings: Settings) -> None:
    run = trace("dsu_nodes.c", settings)
    joined = [s for s in run.snapshots if s.call_stack == ["main"] and len(links(s)) == 3]
    assert joined
    snap = joined[0]
    assert snap.logical_graph is not None
    assert snap.logical_graph.is_forest
    assert links(snap) == {
        ("vertex-1", "vertex-0", "parent"),
        ("vertex-3", "vertex-2", "parent"),
        ("vertex-2", "vertex-0", "parent"),
    }
    # The remaining roots (0 and 4) still show their self-parent edge.
    assert self_loops(snap) == {("vertex-0", "parent"), ("vertex-4", "parent")}
    labels = [n.label for n in snap.logical_graph.nodes]
    assert labels[0] == "Node 0 (rank: 2)"


def test_dsu_table_fill_never_reads_a_fresh_block_as_an_edge(settings: Settings) -> None:
    # Until the first join every vertex is its own root, including the step where a
    # fresh, uninitialised block was just stored in the table.
    run = trace("dsu_nodes.c", settings)
    source = fixture_source("dsu_nodes.c").splitlines()
    first_join = next(i for i, text in enumerate(source, 1) if text.strip().startswith("join("))
    filling = [s for s in run.snapshots if s.call_stack == ["main"] and s.line <= first_join]
    with_table = [s for s in filling if s.logical_graph and s.logical_graph.nodes]
    assert with_table
    for snap in with_table:
        assert links(snap) == set(), (snap.line, logical_edges(snap))
        assert {label for _, label in self_loops(snap)} <= {"parent"}


def test_dsu_vertices_show_fields_and_self_parent_from_initialisation(
    settings: Settings,
) -> None:
    run = trace("dsu_nodes.c", settings)
    source = fixture_source("dsu_nodes.c").splitlines()
    first_join = next(i for i, text in enumerate(source, 1) if text.strip().startswith("join("))
    filling = [s for s in run.snapshots if s.call_stack == ["main"] and s.line < first_join]

    # From the stop where its block is stored, vertex 0 carries every scalar field,
    # long before any join edge exists (and before its parent is even set).
    stored = next(s for s in filling if any(n.type != "LogicalVertex" for n in s.graph.nodes))
    assert not self_loops(stored)
    vertex0 = vertex(stored, 0)
    assert set(vertex0.fields) == {"vertex", "id", "rank"}
    assert vertex0.label == "Node 0 (rank: 0)"  # rank == index 0 is still shown

    # Once ``nodes[i]->parent = nodes[i]`` ran, vertex i loops to itself, rank 0.
    for i in range(5):
        rooted = next(s for s in filling if ("vertex-" + str(i), "parent") in self_loops(s))
        node = vertex(rooted, i)
        assert (node.fields["id"], node.fields["rank"]) == (i, 0)
        assert node.label == f"Node {i} (rank: 0)"

    # The physical view keeps the real memory cards (every field, the parent
    # pointer included) instead of projected vertices while nothing is joined.
    assert all(n.type != "LogicalVertex" for s in run.snapshots for n in s.graph.nodes)


# --------------------------------------------------------------------------- matrices
def test_matrix_dp_reports_row_and_column_access(settings: Settings) -> None:
    run = trace("matrix_dp.c", settings)
    accesses = [
        (s, m)
        for s in run.snapshots
        if (m := array(s, "dp")) is not None and m.access and m.access.col_val is not None
    ]
    in_loop = [(s, m) for s, m in accesses if m.access and m.access.row_var == "i"]
    assert in_loop
    snap, matrix = in_loop[-1]
    assert matrix.kind == "matrix"
    assert matrix.dimensions == [4, 5]
    assert matrix.access is not None
    assert matrix.access.col_var == "j"
    assert matrix.access.row_val == snap.stack_frames.locals["i"]
    assert matrix.access.col_val == snap.stack_frames.locals["j"]
    assert matrix.access.target_repr == (
        f"dp[i][j] -> dp[{matrix.access.row_val}][{matrix.access.col_val}]"
    )
    # Literal subscripts (``printf("%d", dp[3][4])``) resolve too.
    _, last = accesses[-1]
    assert last.access is not None
    assert (last.access.row_val, last.access.col_val) == (3, 4)
    final = array(run.snapshots[-1], "dp")
    assert final is not None
    assert final.rows is not None
    assert final.rows[3][4] == 35


def test_caller_matrices_stay_visible_inside_a_helper(settings: Settings) -> None:
    run = trace("matrix_min_path.c", settings)
    assert "min path sum=12\n" in run.stdout
    source = fixture_source("matrix_min_path.c").splitlines()
    call_line = next(i for i, text in enumerate(source, 1) if "= min(" in text)

    inside = [s for s in run.snapshots if s.call_stack == ["main", "min"]]
    assert inside
    for snap in inside:
        # min() has no arrays of its own: both matrices belong to main (depth 0).
        cost, dp = array(snap, "cost"), array(snap, "dp")
        assert cost is not None
        assert dp is not None
        assert (cost.frame_depth, dp.frame_depth) == (0, 0)
        assert dp.kind == "matrix"
        assert dp.dimensions == [4, 5]

        (caller,) = snap.stack_frames.callers
        assert (caller.depth, caller.function, caller.line) == (0, "main", call_line)
        i, j = caller.locals["i"], caller.locals["j"]
        assert set(snap.stack_frames.locals) == {"a", "b"}
        # Access and cursors are resolved in main at its call site, with main's i, j.
        assert dp.access is not None
        assert (dp.access.row_val, dp.access.col_val) == (i, j)
        assert dp.access.target_repr == f"dp[i][j] -> dp[{i}][{j}]"
        assert dp.active_indices == {"i": i, "j": j}
        # The values read through main's base address match what min() receives.
        assert dp.rows is not None
        assert isinstance(i, int)
        assert isinstance(j, int)
        assert snap.stack_frames.locals == {"a": dp.rows[i - 1][j], "b": dp.rows[i][j - 1]}

    # A leaf frame never reports caller frames, and its arrays are at its own depth.
    in_main = [s for s in run.snapshots if s.call_stack == ["main"]]
    assert all(not s.stack_frames.callers for s in in_main)
    assert all(a.frame_depth == 0 for s in in_main for a in s.arrays)


def test_caller_locals_written_through_pointers_are_fresh(settings: Settings) -> None:
    # swap() writes main's x and y through pointers while main is suspended; main's
    # cached locals are re-read through their addresses at every stop in swap.
    run = trace("out_params.c", settings)
    assert run.stdout == "x=2 y=1 steps=1\n"
    source = fixture_source("out_params.c").splitlines()

    def line_of(text: str) -> int:
        return next(i for i, line in enumerate(source, 1) if line.strip() == text)

    in_swap = {s.line: s for s in run.snapshots if s.call_stack == ["main", "swap"]}

    def main_locals(line: int) -> dict[str, int | float | str]:
        (caller,) = in_swap[line].stack_frames.callers
        assert caller.function == "main"
        return caller.locals

    assert main_locals(line_of("*a = *b;")) == {"x": 1, "y": 2, "steps": 0}
    assert main_locals(line_of("*b = t;")) == {"x": 2, "y": 2, "steps": 0}
    assert main_locals(line_of("}")) == {"x": 2, "y": 1, "steps": 0}  # swap's closing brace


def test_int_pointer_matrix_is_rendered(settings: Settings) -> None:
    run = trace("int_ptr_matrix.c", settings)
    filled = [
        m
        for s in run.snapshots
        if (m := array(s, "grid")) is not None and m.rows and all(m.rows) and len(m.rows) == 3
    ]
    assert filled
    assert filled[-1].rows == [[0, 1, 2, 3], [10, 11, 12, 13], [20, 21, 22, 23]]
    assert filled[-1].kind == "matrix"


def test_int_pointer_matrix_rows_stay_aligned_while_freed(settings: Settings) -> None:
    run = trace("int_ptr_matrix.c", settings)
    grids = [m for s in run.snapshots if (m := array(s, "grid")) is not None]
    # Every stop reports all three row slots, however many rows are allocated.
    assert grids
    assert all(m.dimensions == [3, 4] for m in grids)
    assert all(m.rows is not None and len(m.rows) == 3 for m in grids)

    rows_seen = [m.rows for m in grids]
    assert [[0, 0, 0, 0], [], []] in rows_seen  # only grid[0] allocated so far
    assert [[], [10, 11, 12, 13], [20, 21, 22, 23]] in rows_seen  # after free(grid[0])
    assert [[], [], [20, 21, 22, 23]] in rows_seen  # after free(grid[1])

    # An access never targets a row slot without a readable block.
    for m in grids:
        if m.access is not None and m.access.row_val is not None and m.rows is not None:
            assert m.rows[m.access.row_val], m.access.target_repr


# --------------------------------------------------------------------------- lists
def test_circular_list_closes_the_ring(settings: Settings) -> None:
    run = trace("circular_list.c", settings)
    ring = [s for s in run.snapshots if len(s.graph.edges) == 4]
    assert ring
    snap = ring[0]
    assert {e.label for e in snap.graph.edges} == {"link"}
    out_deg = Counter(e.source for e in snap.graph.edges)
    in_deg = Counter(e.target for e in snap.graph.edges)
    assert set(out_deg.values()) == {1}
    assert set(in_deg.values()) == {1}
    assert len(snap.graph.nodes) == 4


def test_doubly_list_links_both_directions(settings: Settings) -> None:
    run = trace("doubly_list.c", settings)
    snap = max(run.snapshots, key=lambda s: len(s.graph.edges))
    nexts = {(e.source, e.target) for e in snap.graph.edges if e.label == "next"}
    prevs = {(e.target, e.source) for e in snap.graph.edges if e.label == "prev"}
    assert len(nexts) == 2
    assert nexts == prevs
    assert all(n.self_ref_order == ["prev", "next"] for n in snap.graph.nodes)


CrawlRecord = tuple[set[str], CrawlResult]
"""Root variables of the frame, and what the crawl returned."""


def record_crawls(monkeypatch: pytest.MonkeyPatch) -> list[CrawlRecord]:
    crawls: list[CrawlRecord] = []
    crawl = PointerCrawler.crawl

    def recording(self: PointerCrawler, frame: ClassifiedFrame, step: StepFrame) -> CrawlResult:
        result = crawl(self, frame, step)
        crawls.append(({display_name(label) for label in frame.struct_roots}, result))
        return result

    monkeypatch.setattr(PointerCrawler, "crawl", recording)
    return crawls


def assert_held_through(roots: set[str], holder: str, fields: set[str]) -> None:
    """A holder is a path from a frame variable through real link fields."""
    variable, *path = holder.split("->")
    assert variable in roots, holder
    assert set(path) <= fields, holder


def test_doubly_list_decoded_words_cover_links(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    crawls = record_crawls(monkeypatch)
    run = trace("doubly_list.c", settings)
    assert run.completed.exit_code == 0

    # Three nodes linked both ways, on many consecutive steps (retained orphans included).
    linked = [(roots, c) for roots, c in crawls if len(c.graph.edges) == 4]
    assert len(linked) > 1
    for roots, result in linked:
        assert not result.truncated
        assert len(result.graph.nodes) == 3
        for node in result.graph.nodes:
            decoded = result.decoded[node.id]
            assert decoded.complete
            assert_held_through(roots, result.holders[node.id], {"next", "prev"})
            targets = [node.fields[f] for f in ("next", "prev") if node.fields[f] != "NULL"]
            assert targets
            assert all(int(t, 16) in decoded.words for t in targets), node.fields


def test_ring_holders_are_paths_from_variables_on_every_step(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    crawls = record_crawls(monkeypatch)
    assert trace("circular_list.c", settings).completed.exit_code == 0
    # Closed ring: cells two links away from every variable, on consecutive steps.
    rings = [(roots, c) for roots, c in crawls if len(c.graph.edges) == 4]
    assert len(rings) > 1
    for roots, result in rings:
        assert {n.id for n in result.graph.nodes} <= set(result.holders)
        for node in result.graph.nodes:
            assert_held_through(roots, result.holders[node.id], {"link"})
    assert any(h.count("->") >= 2 for _, c in rings for h in c.holders.values())


def test_layout_probe_and_raw_reads_on_a_real_inferior(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    probes: list[tuple[InferiorLayout | None, dict[tuple[int, int], bytes | None]]] = []
    crawl = PointerCrawler.crawl

    def probing(self: PointerCrawler, frame: ClassifiedFrame, step: StepFrame) -> CrawlResult:
        if not probes:
            evaluator = self.ins.evaluator
            layout = probe_layout(evaluator)
            ranges = [(0x0, 8)]
            if layout is not None:
                ranges.append((layout.data_start, layout.data_end - layout.data_start))
            probes.append((layout, evaluator.read_memory_many(ranges)))
        return crawl(self, frame, step)

    monkeypatch.setattr(PointerCrawler, "crawl", probing)
    assert trace("doubly_list.c", settings).completed.exit_code == 0

    ((layout, reads),) = probes
    assert layout is not None
    assert layout.word_size == struct.calcsize("P")
    assert layout.data_start < layout.data_end
    region = (layout.data_start, layout.data_end - layout.data_start)
    data = reads[region]
    assert data is not None
    assert len(data) == region[1]
    assert reads[(0x0, 8)] is None


# --------------------------------------------------------------------------- heap lifecycle
def test_freed_block_is_shown_then_dangles_then_is_purged(settings: Settings) -> None:
    run = trace("leak_and_uaf.c", settings)
    lines = [s.line for s in run.snapshots]

    def freed_nodes(snap: ExecutionSnapshot) -> list[GraphNode]:
        return [n for n in snap.graph.nodes if n.is_freed]

    after_free = run.snapshots[lines.index(17)]  # the step right after free(gone)
    (freed,) = freed_nodes(after_free)
    assert freed.label == "FREED"
    assert freed.pointers == ["gone"]
    assert freed.is_dangling
    assert freed.fields["id"] == 2  # last observed contents, never re-read
    assert freed.freed_via == "free"
    assert freed.freed_by == "gone"

    still_dangling = run.snapshots[lines.index(19)]
    assert [n.id for n in freed_nodes(still_dangling)] == [freed.id]

    after_reset = run.snapshots[lines.index(20)]  # gone = NULL executed
    assert not freed_nodes(after_reset)

    # ``kept = NULL`` leaks its block: from the next stop to the end of the trace it is
    # drawn only as a leaked card, replayed from the ledger.
    after_drop = run.snapshots[lines.index(21) :]
    (kept,) = {w.address for s in after_drop for w in s.memory_warnings if w.kind == "leak"}
    for snap in after_drop:
        assert [(n.id, n.status) for n in snap.graph.nodes] == [(kept, "leaked")]


# --------------------------------------------------------------------------- memory safety
def test_dangling_pointer_and_use_after_free_read_are_flagged_live(settings: Settings) -> None:
    run = trace("leak_and_uaf.c", settings)
    lines = [s.line for s in run.snapshots]

    before_free = run.snapshots[lines.index(16)]
    assert before_free.stack_frames.hazards == {}

    after_free = run.snapshots[lines.index(17)]  # free(gone) executed
    dangling = after_free.stack_frames.hazards["gone"]
    assert dangling.kind == "dangling"
    assert dangling.address == after_free.stack_frames.locals["gone"]
    assert dangling.freed_via == "free"
    assert after_free.memory_warnings == []  # nothing was read through it yet

    after_read = run.snapshots[lines.index(18)]  # int stale = gone->id; executed
    (warning,) = after_read.memory_warnings
    assert (warning.kind, warning.access, warning.line) == ("use_after_free", "read", 17)
    assert (warning.expression, warning.pointer, warning.target) == ("gone->id", "gone", "stale")
    assert warning.address == dangling.address
    taint = after_read.stack_frames.hazards["stale"]
    assert (taint.kind, taint.line, taint.expression) == ("uaf_read", 17, "gone->id")
    assert after_read.stack_frames.locals["stale"] != 2  # allocator metadata, not the old id

    after_reset = run.snapshots[lines.index(20)]  # gone = NULL executed
    assert "gone" not in after_reset.stack_frames.hazards
    assert after_reset.stack_frames.hazards["stale"].kind == "uaf_read"  # never reassigned
    unsafe = [s.step for s in run.snapshots if any(w.kind != "leak" for w in s.memory_warnings)]
    assert unsafe == [after_read.step]


def test_out_of_bounds_accesses_are_flagged_when_bounds_are_proven(settings: Settings) -> None:
    run = trace("out_of_bounds.c", settings)
    found = [
        (w.access, w.line, w.expression, w.index, w.length, w.target)
        for s in run.snapshots
        for w in s.memory_warnings
    ]
    assert found == [
        ("read", 13, "scores[k]", 4, 4, "total"),  # stack array, DWARF bound
        ("write", 18, "slots[3]", 3, 3, None),  # heap buffer, captured malloc size
        ("read", 23, "g->cells[1][3]", 3, 3, "beyond"),  # struct member row
    ]
    last = run.snapshots[-1].stack_frames.hazards
    assert last["total"].kind == "oob_read"
    assert last["beyond"].kind == "oob_read"
    assert "corner" not in last
    assert "peek" not in last
    # total includes the out-of-bounds read scores[4] (undefined) and beyond reads past
    # the struct: only the defined values are compared.
    assert run.stdout.split()[1:4] == ["4", "3", "6"]


@pytest.mark.parametrize(
    "name",
    ["avl_rotations.c", "dijkstra.c", "dsu_array.c", "matrix_dp.c", "quicksort.c", "doubly_list.c"],
)
def test_correct_programs_raise_no_memory_warnings(settings: Settings, name: str) -> None:
    run = trace(name, settings)
    assert all(s.memory_warnings == [] for s in run.snapshots)
    tainted = [
        h for s in run.snapshots for h in s.stack_frames.hazards.values() if h.kind != "dangling"
    ]
    assert tainted == []


# --------------------------------------------------------------------------- syntax-driven
def test_value_origin_marks_the_quicksort_pivot(settings: Settings) -> None:
    run = trace("quicksort.c", settings)
    marked = [
        s for s in run.snapshots if "pivot" in s.value_origins and s.call_stack[-1] == "partition"
    ]
    assert marked
    snap = marked[0]
    high = snap.stack_frames.locals["high"]
    assert snap.value_origins["pivot"].array == "arr"
    assert snap.value_origins["pivot"].index == high
    arr = array(snap, "arr")
    assert arr is not None
    assert arr.capacity == 6  # length proven from the caller's fixed array
    assert run.stdout == "1 9\n"


# --------------------------------------------------------------------------- engine
def test_compile_error_event(settings: Settings) -> None:
    events = list(TraceEngine(settings).run("int main(void) { return x; }"))
    assert len(events) == 1
    assert isinstance(events[0], CompileErrorEvent)
    assert "x" in events[0].stderr
    assert str(settings.workspace_root) not in events[0].stderr


def test_crash_completes_with_signal(settings: Settings) -> None:
    events = list(TraceEngine(settings).run(fixture_source("segfault.c")))
    last = events[-1]
    assert isinstance(last, CompletedEvent)
    assert last.signal == "SIGSEGV"


def test_closing_the_stream_early_tears_everything_down(settings: Settings) -> None:
    cancel = threading.Event()
    engine = TraceEngine(settings, cancel_event=cancel)
    stream = engine.run(fixture_source("avl_rotations.c"))
    for count, _ in enumerate(stream, start=1):
        if count == 25:
            break
    stream.close()
    assert engine.session is not None
    assert not engine.session.transport.alive
    # Only the lazily built allocator shim cache may stay (a per-process build artefact).
    assert [p.name for p in settings.workspace_root.iterdir()] in ([], [SHIM_CACHE_DIR])


def test_cancel_event_stops_the_trace_silently(settings: Settings) -> None:
    cancel = threading.Event()
    seen = 0
    for event in TraceEngine(settings, cancel_event=cancel).run(fixture_source("avl_rotations.c")):
        seen += 1
        assert isinstance(event, ExecutionSnapshot)
        if seen == 10:
            cancel.set()
    assert seen == 10


# MI budget of the AVL trace with the in-GDB extension (M15.5), measured 2026-12-12
# (2,490 stops) plus 10 % headroom. Command counts are deterministic, unlike wall time.
# Before the extension: 40,627 evaluations in 11,978 batches.
AVL_MAX_EVALUATIONS = 3_125  # measured 2,841 (one ``keys`` array read per stop)
AVL_MAX_BATCHES = 12_837  # measured 11,670 (every extension call is its own batch)


def test_avl_mi_budget(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    batches: list[list[str]] = []
    original = MiTransport.send_many

    def spy(self: MiTransport, commands: Iterable[str], timeout: float) -> list[int]:
        batch = list(commands)
        if batch:
            batches.append(batch)
        return original(self, batch, timeout)

    monkeypatch.setattr(MiTransport, "send_many", spy)
    events = list(TraceEngine(settings).run(fixture_source("avl_rotations.c")))
    assert isinstance(events[-1], CompletedEvent)
    verbs = Counter(command.split(maxsplit=1)[0] for batch in batches for command in batch)
    assert verbs["-data-evaluate-expression"] <= AVL_MAX_EVALUATIONS
    assert len(batches) <= AVL_MAX_BATCHES
    stops = sum(1 for e in events if isinstance(e, ExecutionSnapshot))
    assert verbs["-tracelab-frames"] == stops  # one frame read per stop
    assert verbs["-tracelab-crawl"] <= stops
    assert verbs["-stack-list-variables"] == 0
    # Struct derefs no longer travel over MI: the crawl reads them inside GDB.
    assert not [c for b in batches for c in b if c.startswith('-data-evaluate-expression "*((')]


# --------------------------------------------------------------------------- long_double_overflow
def test_long_double_past_dbl_max_reaches_the_wire_as_text(settings: Settings) -> None:
    run = trace("long_double_overflow.c", settings)
    last = json.loads(run.snapshots[-1].model_dump_json())
    wide = next(a for a in last["arrays"] if a["name"] == "wide")
    high, low, finite = wide["elements"]
    digits = re.compile(r"[\d.]+e\+(?:399|400)")  # the long double format sets the precision
    assert digits.fullmatch(high)
    assert low == f"-{high}"
    assert finite == 2.5
    assert last["stack_frames"]["locals"]["one"] == high
