"""Words, holders and truncation the pointer crawler reports per step (no gcc/gdb)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

import pytest

from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.context import StopContext
from tracelab.analysis.scope_filter import ScopeFilter
from tracelab.config import Settings
from tracelab.contracts.snapshot import AllocationSite
from tracelab.dwarf.type_resolver import TypeResolver
from tracelab.gdb.errors import TraceCancelled
from tracelab.heap import address_space
from tracelab.heap.address_space import AddressLayout
from tracelab.heap.lifecycle import BlockState
from tracelab.inspect.array_reads import typed_slice_expr
from tracelab.inspect.classifier import ClassifiedFrame
from tracelab.inspect.context import Inspectors, StepFrame
from tracelab.inspect.crawl_state import CrawlResult
from tracelab.inspect.pointer_crawler import PointerCrawler
from tracelab.inspect.snapshot_builder import build_inspectors

from .crawl_fakes import EvaluatorCrawler

SOURCE = """\
struct Link { int tag; struct Link *next; };
int main(void) {
    struct Link *chain = 0;
    return 0;
}
"""

PTYPES = {
    "struct Link": "type = struct Link {\n    int tag;\n    struct Link *next;\n}",
    "struct Pair": "type = struct Pair {\n    int a;\n    char *s;\n}",
    "struct Holder": "type = struct Holder {\n    int n;\n    struct Pair p;\n}",
    "struct Item": "type = struct Item {\n    int id;\n    double score;\n}",
    "struct Box": "type = struct Box {\n    int w;\n    struct Item it;\n}",
    "struct Vertex": "type = struct Vertex {\n    int label;\n    struct Vertex *adj[2];\n}",
    "struct Samples": "type = struct Samples {\n    int n;\n    long vals[8];\n}",
    "struct Graph": "type = struct Graph {\n    int n;\n    struct Link **heads;\n}",
    "struct Table": "type = struct Table {\n    struct Link **heads;\n}",
    "struct Bag": "type = struct Bag {\n    int n;\n    struct Item *items;\n}",
    "struct Cargo": "type = struct Cargo {\n    int n;\n    void *payload;\n}",
    "Handle": "type = void *",
    "Score": "type = int",
    "struct Parcel": "type = struct Parcel {\n    int n;\n    Handle payload;\n}",
    "struct Rack": "type = struct Rack {\n    int n;\n    Handle slots[2];\n}",
    "struct Veiled": "type = struct Veiled {\n    int n;\n    Opaque payload;\n}",
    "struct Shelf": "type = struct Shelf {\n    int n;\n    Opaque slots[2];\n}",
    "struct Cell": (
        "type = struct Cell {\n    int n;\n    union {\n        int i;\n        float f;\n    };\n"
        "    struct {\n        int x;\n    } at[2];\n}"
    ),
    "struct Grid": (
        "type = struct Grid {\n    int rows;\n    int (*mat)[4];\n    struct Link *(*links)[2];\n"
        "    void (*run)(void *);\n    struct {\n        int x;\n    } *cells;\n"
        "    struct Item tail[];\n}"
    ),
    "struct Slot": (
        "type = struct Slot {\n    int n;\n    union {\n        int i;\n        char *s;\n    };\n}"
    ),
    "LinkTable": "type = struct Link {\n    int tag;\n    struct Link *next;\n} *[2]",
    "LinkRef3": "type = struct Link {\n    int tag;\n    struct Link *next;\n} ***",
    "struct Rail": "type = struct Rail {\n    int n;\n    LinkTable slots;\n}",
    "struct Deep": "type = struct Deep {\n    int n;\n    LinkRef3 far;\n}",
    "struct Tally": "type = struct Tally {\n    int n;\n    Score s[4];\n}",
}
"""``Opaque`` is a type name ``ptype`` cannot resolve."""

A, B, C, T = "0x4052a0", "0x4052c0", "0x4052e0", "0x405400"
SITE = AllocationSite(line=3, function="main", size=16, step=0)
WORKSPACE = Path("/nonexistent")


@pytest.fixture(autouse=True, params=[1 << 47, 1 << 48], ids=["top47", "top48"])
def address_layout(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> AddressLayout:
    """Every test runs under the x86-64 and the arm64 user address-space size."""
    layout = AddressLayout(request.param)
    monkeypatch.setattr(address_space, "host_layout", lambda: layout)
    return layout


class FakeEvaluator:
    """Answers expressions from a table; raw memory only where a test put some."""

    def __init__(self, answers: Mapping[str, str]) -> None:
        self.answers = dict(answers)
        self.broken: dict[str, Exception] = {}
        """Expressions whose evaluation raises (a debugger failure mid-crawl)."""
        self.memory: dict[tuple[int, int], bytes] = {}
        self.memory_reads = 0

    def evaluate(self, expr: str) -> str | None:
        return self.evaluate_many([expr])[expr]

    def evaluate_many(self, exprs: Iterable[str]) -> dict[str, str | None]:
        ordered = list(exprs)
        for expr in ordered:
            if expr in self.broken:
                raise self.broken[expr]
        return {e: self.answers.get(e) for e in ordered}

    def evaluate_int(self, expr: str) -> int | None:
        raw = self.answers.get(expr)
        return int(raw) if raw is not None and raw.isdigit() else None

    def read_memory_many(
        self, ranges: Sequence[tuple[int, int]]
    ) -> dict[tuple[int, int], bytes | None]:
        assert self.memory, "the crawler decodes typed values only"
        self.memory_reads += 1
        return {r: self.memory.get(r) for r in ranges}


def deref(struct: str, addr: str) -> str:
    return f"*(({struct} *){addr})"


def make(
    answers: Mapping[str, str], settings: Settings | None = None
) -> tuple[Inspectors, FakeEvaluator]:
    source = CSourceIndex(SOURCE)
    evaluator = FakeEvaluator(answers)
    types = TypeResolver(lambda name: PTYPES.get(name.strip(), ""))
    ins = build_inspectors(
        settings or Settings(workspace_root=WORKSPACE),
        source,
        ScopeFilter(source),
        evaluator,
        types,
        extension=EvaluatorCrawler(evaluator, types),
    )
    return ins, evaluator


def crawl(ins: Inspectors, roots: Mapping[str, tuple[str, str]], step: int = 1) -> CrawlResult:
    frame = ClassifiedFrame(struct_roots=dict(roots))
    ctx = StopContext("main", 3, ("main",))
    return PointerCrawler(ins).crawl(frame, StepFrame(ctx=ctx, step=step))


CHAIN = {
    deref("struct Link", A): f"{{tag = 1, next = {B}}}",
    deref("struct Link", B): "{tag = 2, next = 0x0}",
}


def test_crawl_records_pointer_words_per_block() -> None:
    ins, _ = make(CHAIN)
    result = crawl(ins, {"chain": (A, "struct Link")})

    assert int(B, 16) in result.decoded[A].words
    assert 1 in result.decoded[A].words  # integer fields are words too
    assert result.decoded[A].complete is True
    assert result.decoded[B].words == [2]  # a NULL pointer is no word
    assert result.holders == {A: "chain", B: "chain->next"}
    assert result.truncated is False


def test_crawl_reports_truncation() -> None:
    ins, _ = make(CHAIN, Settings(workspace_root=WORKSPACE, max_graph_nodes=1))
    result = crawl(ins, {"chain": (A, "struct Link")})
    assert result.truncated is True
    assert list(result.decoded) == [A]

    ins, _ = make(CHAIN, Settings(workspace_root=WORKSPACE, max_graph_nodes=2))
    assert crawl(ins, {"chain": (A, "struct Link")}).truncated is False


def test_live_nodes_carry_their_allocation_site() -> None:
    ins, _ = make(CHAIN)
    ins.heap.record_allocation(A, 16, SITE)
    nodes = {n.id: n for n in crawl(ins, {"chain": (A, "struct Link")}).graph.nodes}
    assert nodes[A].allocation == SITE
    assert nodes[B].allocation is None  # reached, never seen allocated: untracked


def test_retained_orphans_are_decoded_but_have_no_holder() -> None:
    ins, _ = make(CHAIN)
    crawl(ins, {"chain": (A, "struct Link")}, step=1)
    orphaned = crawl(ins, {}, step=2)  # ``chain`` went out of scope
    assert A in orphaned.decoded
    assert orphaned.holders == {}  # nothing references A, so nothing holds B through it


LIST = ["0x405300", "0x405320", "0x405340", "0x405360", "0x405380"]
STRAY = "0x4053a0"
LINKED_LIST = {
    **{
        deref("struct Link", addr): f"{{tag = {i + 1}, next = {nxt}}}"
        for i, (addr, nxt) in enumerate(zip(LIST, [*LIST[1:], "0x0"], strict=True))
    },
    deref("struct Link", STRAY): f"{{tag = 9, next = {LIST[2]}}}",  # points into the list
}
LIST_HOLDERS = {addr: "->".join(["head", *["next"] * i]) for i, addr in enumerate(LIST)}


def test_holders_follow_references_on_every_step() -> None:
    ins, _ = make(LINKED_LIST)
    # From step 2 on, every block is also a retained orphan seeded before its parent.
    for step in (1, 2, 3):
        result = crawl(ins, {"head": (LIST[0], "struct Link")}, step=step)
        assert result.holders == LIST_HOLDERS, step


def test_a_dropped_node_pointing_into_the_list_neither_steals_nor_erases_holders() -> None:
    ins, _ = make(LINKED_LIST)
    roots = {"head": (LIST[0], "struct Link"), "stray": (STRAY, "struct Link")}
    first = crawl(ins, roots, step=1)
    assert first.holders[STRAY] == "stray"
    assert first.holders[LIST[2]] == "stray->next"  # the shortest real path wins

    dropped = crawl(ins, {"head": (LIST[0], "struct Link")}, step=2)  # ``stray`` is gone
    assert STRAY in dropped.decoded  # still crawled as a retained orphan
    assert dropped.holders == LIST_HOLDERS


def test_a_visit_that_fails_midway_leaves_the_block_incomplete() -> None:
    ins, evaluator = make({deref("struct Bag", A): f"{{n = 2, items = {B}}}"})
    # ``items`` points at a struct array: reading it fails after ``n`` and ``items`` were decoded.
    evaluator.broken[typed_slice_expr("struct Item", B, 2)] = RuntimeError("gdb hiccup")
    result = crawl(ins, {"bag": (A, "struct Bag")})
    assert result.decoded[A].words == [2, int(B, 16)]
    assert result.decoded[A].complete is False


def test_a_trace_abort_during_a_visit_still_propagates() -> None:
    ins, evaluator = make({deref("struct Bag", A): f"{{n = 2, items = {B}}}"})
    evaluator.broken[typed_slice_expr("struct Item", B, 2)] = TraceCancelled("cancelled")
    with pytest.raises(TraceCancelled):
        crawl(ins, {"bag": (A, "struct Bag")})


def test_nested_struct_holding_a_pointer_makes_the_block_incomplete() -> None:
    ins, _ = make(
        {
            deref("struct Holder", A): f'{{n = 1, p = {{a = 2, s = {C} "hi"}}}}',
            deref("struct Box", B): "{w = 3, it = {id = 4, score = 0.5}}",
        }
    )
    result = crawl(ins, {"h": (A, "struct Holder"), "box": (B, "struct Box")})
    assert result.decoded[A].complete is False
    assert result.decoded[B].complete is True  # a nested struct without pointers hides none


def test_unnamed_members_show_opaquely_and_count_by_what_they_hold() -> None:
    cell = "{n = 1, {i = 2, f = 0}, at = {{x = 1}, {x = 2}}}"
    ins, _ = make(
        {deref("struct Cell", A): cell, deref("struct Slot", B): f"{{n = 1, {{i = 2, s = {C}}}}}"}
    )
    result = crawl(ins, {"cell": (A, "struct Cell"), "slot": (B, "struct Slot")})
    shown = {node.id: node.fields for node in result.graph.nodes}
    assert shown[A] == {"n": 1, "<anonymous 1>": "{i = 2, f = 0}", "at": "{{x = 1}, {x = 2}}"}
    assert result.decoded[A].complete  # no pointer may hide in it
    assert not result.decoded[B].complete
    assert result.embedded_arrays == []


def test_pointers_to_what_is_no_struct_never_lead_to_a_copy_of_their_owner() -> None:
    """Each target used to be read as another ``struct Grid``."""
    fields = (
        f"{{rows = 2, mat = {T}, links = {B}, run = 0x401140 <visit>, cells = {C}, tail = {T}}}"
    )
    grid = "{rows = 9, mat = 0x0, links = 0x0, run = 0x0, cells = 0x0, tail = 0x0}"
    answers = {deref("struct Grid", addr): grid for addr in (T, B, C, "0x401140")}
    answers |= {f"*(struct Grid[2]*)({addr})": f"{{{grid}, {grid}}}" for addr in (T, B, C)}
    ins, _ = make(answers | {deref("struct Grid", A): fields})
    result = crawl(ins, {"g": (A, "struct Grid")})
    assert [node.id for node in result.graph.nodes] == [A]
    assert result.embedded_arrays == []
    decoded = result.decoded[A]
    assert {int(T, 16), int(B, 16), int(C, 16)} <= set(decoded.words)
    assert decoded.pointers == [int(B, 16)]  # only ``links`` leads to more pointers


def test_capped_embedded_array_makes_the_block_incomplete() -> None:
    answers = {deref("struct Samples", A): "{n = 8, vals = {1, 2, 3, 4, 5, 6, 7, 8}}"}
    ins, _ = make(answers, Settings(workspace_root=WORKSPACE, max_struct_buffer_elements=4))
    capped = crawl(ins, {"s": (A, "struct Samples")})
    assert capped.decoded[A].complete is False

    ins, _ = make(answers)
    whole = crawl(ins, {"s": (A, "struct Samples")})
    assert whole.decoded[A].complete is True
    assert sorted(whole.decoded[A].words) == [1, 2, 3, 4, 5, 6, 7, 8, 8]  # ``n`` and the items


def test_pointer_array_items_are_words_with_indexed_holders() -> None:
    ins, _ = make(
        {
            deref("struct Vertex", A): f"{{label = 1, adj = {{{B}, 0x0}}}}",
            deref("struct Vertex", B): "{label = 2, adj = {0x0, 0x0}}",
        }
    )
    result = crawl(ins, {"v": (A, "struct Vertex")})
    assert int(B, 16) in result.decoded[A].words
    assert result.decoded[A].complete is True
    assert result.holders[B] == "v->adj[0]"


def test_table_slots_are_words_of_the_owner() -> None:
    ins, _ = make(
        {
            deref("struct Graph", A): f"{{n = 2, heads = {T}}}",
            f"*(void *[2]*)({T})": f"{{{B}, 0x0}}",
            deref("struct Link", B): "{tag = 7, next = 0x0}",
        }
    )
    result = crawl(ins, {"g": (A, "struct Graph")})
    assert {int(T, 16), int(B, 16)} <= set(result.decoded[A].words)
    assert result.decoded[A].complete is True
    assert result.holders[T] == "g->heads"
    assert result.holders[B] == "g->heads[0]"


def test_table_without_an_inferable_length_makes_the_owner_incomplete() -> None:
    ins, _ = make({deref("struct Table", A): f"{{heads = {T}}}"})
    result = crawl(ins, {"t": (A, "struct Table")})
    assert result.decoded[A].words == [int(T, 16)]
    assert result.decoded[A].complete is False


def test_field_pointing_outside_the_heap_window_makes_the_owner_incomplete() -> None:
    """A ``calloc`` of 128 KiB or more lives next to the libraries, outside the window."""
    mmap_table = hex(address_space.host_layout().user_top - 0x8000_0000 + 0x10)
    ins, _ = make({deref("struct Table", A): f"{{heads = {mmap_table}}}"})
    result = crawl(ins, {"t": (A, "struct Table")})
    assert result.decoded[A].words == [int(mmap_table, 16)]
    assert result.decoded[A].complete is False


def test_pointer_holding_fields_are_recorded_as_aimed_words() -> None:
    ins, _ = make(
        {
            deref("struct Cargo", A): f"{{n = 1, payload = {T}}}",
            deref("struct Pair", B): '{a = 1, s = 0x405500 "abc"}',
        }
    )
    result = crawl(ins, {"c": (A, "struct Cargo"), "p": (B, "struct Pair")})
    assert result.decoded[A].pointers == [int(T, 16)]  # void *: may hold anything
    assert result.decoded[A].complete is True
    assert result.decoded[B].pointers == []  # char *: holds no pointer by its type


def test_typedef_pointer_field_is_recorded_as_aimed() -> None:
    """``typedef void *Handle;``: the spelling hides the ``*``, the resolved type does not."""
    ins, _ = make({deref("struct Parcel", A): f"{{n = 1, payload = {T}}}"})
    result = crawl(ins, {"p": (A, "struct Parcel")})
    assert result.decoded[A].pointers == [int(T, 16)]
    assert result.decoded[A].complete is True


def test_embedded_array_of_typedef_pointers_records_its_slots_as_aimed() -> None:
    ins, _ = make({deref("struct Rack", A): f"{{n = 1, slots = {{{T}, 0x0}}}}"})
    result = crawl(ins, {"r": (A, "struct Rack")})
    assert result.decoded[A].pointers == [int(T, 16)]
    assert result.decoded[A].words == [1, int(T, 16)]
    assert result.decoded[A].complete is True


def test_unresolvable_field_type_is_aimed_and_its_array_leaves_the_owner_incomplete() -> None:
    ins, _ = make(
        {
            deref("struct Veiled", A): f"{{n = 1, payload = {T}}}",
            deref("struct Shelf", B): f"{{n = 1, slots = {{{T}, 0x0}}}}",
        }
    )
    result = crawl(ins, {"v": (A, "struct Veiled"), "s": (B, "struct Shelf")})
    assert result.decoded[A].pointers == [int(T, 16)]
    assert result.decoded[B].pointers == [int(T, 16)]
    assert result.decoded[B].complete is False  # what an ``Opaque`` element holds is unknown


def test_a_typedef_of_a_struct_pointer_array_links_every_slot() -> None:
    """``typedef struct Link *LinkTable[2];`` draws like ``struct Link *slots[2]``."""
    ins, _ = make(
        {
            deref("struct Rail", A): f"{{n = 1, slots = {{{B}, 0x0}}}}",
            deref("struct Link", B): "{tag = 7, next = 0x0}",
        }
    )
    result = crawl(ins, {"r": (A, "struct Rail")})
    assert [(e.target, e.label) for e in result.graph.edges] == [(B, "slots[0]")]
    assert result.decoded[A].complete is True


def test_a_triple_pointer_typedef_is_never_read_as_the_struct() -> None:
    ins, _ = make(
        {
            deref("struct Deep", A): f"{{n = 1, far = {B}}}",
            deref("struct Link", B): "{tag = 7, next = 0x0}",  # what misreading it would show
        }
    )
    result = crawl(ins, {"d": (A, "struct Deep")})
    assert [node.id for node in result.graph.nodes] == [A]


def test_embedded_array_of_an_int_typedef_holds_no_pointer() -> None:
    ins, _ = make({deref("struct Tally", A): f"{{n = 4, s = {{{int(T, 16)}, 2, 3, 4}}}}"})
    result = crawl(ins, {"t": (A, "struct Tally")})
    assert result.decoded[A].pointers == []
    assert result.decoded[A].words == [4, int(T, 16), 2, 3, 4]
    assert result.decoded[A].complete is True


def test_function_or_image_pointers_keep_the_owner_complete() -> None:
    ins, _ = make({deref("struct Pair", A): "{a = 1, s = 0x401136 <banner>}"})
    result = crawl(ins, {"p": (A, "struct Pair")})
    assert result.decoded[A].complete is True


CLEAN = {deref("struct Link", A): "{tag = 1, next = 0x0}"}
# glibc's tcache writes ``addr >> 12`` into the first word of a chunk it frees, its key
# into the second.
PAGE = int(A, 16) >> 12
TCACHE_KEY = 0xD903FA0C9348E75F
POISONED = {deref("struct Link", A): f"{{tag = {PAGE}, next = {TCACHE_KEY:#x}}}"}


def _crawl_then_poison(ins: Inspectors, evaluator: FakeEvaluator) -> None:
    crawl(ins, {"chain": (A, "struct Link")}, step=1)
    evaluator.answers = dict(POISONED)
    crawl(ins, {"chain": (A, "struct Link")}, step=2)


def _item(number: int, score: str) -> dict[str, str]:
    return {deref("struct Item", A): f"{{id = {number}, score = {score}}}"}


def _crawl_items(second_word: int, *states: dict[str, str]) -> tuple[Inspectors, FakeEvaluator]:
    """One crawl per state; the chunk's raw head is the page number and ``second_word``."""
    ins, evaluator = make(states[0])
    head = PAGE.to_bytes(8, "little") + second_word.to_bytes(8, "little")
    evaluator.memory = {(int(A, 16), 16): head}
    for step, answers in enumerate(states, start=1):
        evaluator.answers = dict(answers)
        crawl(ins, {"item": (A, "struct Item")}, step=step)
    return ins, evaluator


def test_a_chunk_of_numbers_freed_out_of_sight_is_found_by_its_key() -> None:
    ins, evaluator = _crawl_items(TCACHE_KEY, _item(1, "2.5"), _item(PAGE, "-5.6e+210"))
    assert ins.heap.is_released(A)
    assert evaluator.memory_reads == 1  # only once the first member looked like a link


def test_a_counter_passing_the_page_number_stays_live() -> None:
    ins, _ = _crawl_items(0, _item(PAGE - 1, "0"), _item(PAGE, "0"), _item(PAGE + 1, "0"))
    assert not ins.heap.is_released(A)
    assert ins.heap.exact


def test_a_second_word_no_free_wrote_proves_nothing() -> None:
    """``2.5`` is past the user address space as a word, but it was there before."""
    two_and_a_half = 0x4004000000000000
    live = (_item(PAGE - 1, "2.5"), _item(PAGE, "2.5"), _item(PAGE, "2.5"))
    ins, _ = _crawl_items(two_and_a_half, *live)
    assert not ins.heap.is_released(A)


def test_a_freed_buffer_of_structs_is_never_read_again() -> None:
    """``b->items`` still holds the address after ``free(b->items)``."""
    buffer = typed_slice_expr("struct Item", T, 2)
    items = "{{id = 1, score = 2}, {id = 3, score = 4}}"
    ins, evaluator = make({deref("struct Bag", A): f"{{n = 2, items = {T}}}", buffer: items})
    ins.heap.record_allocation(T, 32, SITE)
    assert [a.name for a in crawl(ins, {"b": (A, "struct Bag")}).embedded_arrays] == ["b->items"]

    ins.heap.mark_freed(T, 2, freed_by="b->items")
    evaluator.broken[buffer] = AssertionError("read a freed block")
    for step in (2, 3, 4):
        result = crawl(ins, {"b": (A, "struct Bag")}, step=step)
        assert result.embedded_arrays == []
        freed = {node.id for node in result.graph.nodes if node.is_freed}
        assert freed == {T}, f"step {step}"


def test_only_freed_blocks_still_drawn_are_sent_to_be_skipped() -> None:
    """Purged addresses only ever grow in number, so they would slow every later stop; a
    stale pointer to one still shows the freed card, whatever GDB read there."""
    link = "{tag = 1, next = 0x0}"
    ins, _ = make({deref("struct Link", addr): link for addr in (A, B, C)})
    for addr in (B, C):
        ins.heap.record_allocation(addr, 16, SITE)
    ins.heap.mark_freed(B, 1, freed_by="b")
    assert ins.heap.purge_unreferenced(2, {}) == [B]
    ins.heap.mark_freed(C, 3, freed_by="c")
    crawler = ins.extension
    assert isinstance(crawler, EvaluatorCrawler)

    crawl(ins, {"a": (A, "struct Link")}, step=3)
    assert crawler.skips == [{int(C, 16)}]

    ins, _ = make(
        {deref("struct Link", A): f"{{tag = 1, next = {B}}}", deref("struct Link", B): link}
    )
    ins.heap.record_allocation(B, 16, SITE)
    ins.heap.mark_freed(B, 1, freed_by="b")
    ins.heap.purge_unreferenced(2, {})
    stale = {node.id: node for node in crawl(ins, {"a": (A, "struct Link")}, step=3).graph.nodes}
    assert stale[B].is_freed
    assert "tag" not in stale[B].fields


def _head(second_word: int) -> dict[tuple[int, int], bytes]:
    return {(int(A, 16), 16): PAGE.to_bytes(8, "little") + second_word.to_bytes(8, "little")}


def test_tracked_block_freed_out_of_sight_makes_the_ledger_inexact() -> None:
    ins, evaluator = make(CLEAN)
    ins.heap.record_allocation(A, 16, SITE)
    ins.heap.tcache_key = TCACHE_KEY
    evaluator.memory = _head(TCACHE_KEY)
    _crawl_then_poison(ins, evaluator)

    block = ins.heap.get(A)
    assert block is not None
    assert block.state is BlockState.FREED
    assert block.freed_via == "tcache"
    assert ins.heap.exact is False
    assert ins.heap.inexact_reason == (
        f"tracked block {A} was freed out of sight (tcache metadata)"
    )


def test_a_tracked_block_holding_a_key_lookalike_stays_live() -> None:
    """``{page, -1.5}`` in a live struct: the process's own key is not there (TL-005)."""
    minus_one_and_a_half = 0xBFF8000000000000
    ins, evaluator = _crawl_items(minus_one_and_a_half, _item(1, "0"))
    ins.heap.record_allocation(A, 16, SITE)
    ins.heap.tcache_key = TCACHE_KEY
    evaluator.answers = _item(PAGE, "-1.5")
    crawl(ins, {"item": (A, "struct Item")}, step=2)
    assert not ins.heap.is_released(A)
    assert ins.heap.exact
    assert evaluator.memory_reads == 1  # settled on the raw head


def test_without_the_key_a_tracked_block_is_never_judged_by_its_members() -> None:
    ins, evaluator = make(CLEAN)
    ins.heap.record_allocation(A, 16, SITE)
    evaluator.memory = _head(TCACHE_KEY)
    _crawl_then_poison(ins, evaluator)
    assert not ins.heap.is_released(A)
    assert ins.heap.exact
    assert evaluator.memory_reads == 0


def test_untracked_block_freed_out_of_sight_keeps_the_ledger_exact() -> None:
    ins, evaluator = make(CLEAN)
    _crawl_then_poison(ins, evaluator)

    block = ins.heap.get(A)
    assert block is not None
    assert block.state is BlockState.FREED
    assert block.freed_via == "tcache"
    assert ins.heap.exact is True


def test_the_extension_reads_a_whole_chain_in_one_call() -> None:
    ins, _ = make(LINKED_LIST)
    result = crawl(ins, {"head": (LIST[0], "struct Link")})
    assert result.holders == LIST_HOLDERS
    assert isinstance(ins.extension, EvaluatorCrawler)
    assert ins.extension.calls == [[int(LIST[0], 16)]]
