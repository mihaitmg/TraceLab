"""Words, holders and truncation the pointer crawler reports per step (no gcc/gdb)."""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from pathlib import Path

import pytest

from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.context import StopContext
from tracelab.analysis.scope_filter import ScopeFilter
from tracelab.config import Settings
from tracelab.contracts.snapshot import AllocationSite
from tracelab.dwarf.type_resolver import TypeResolver
from tracelab.gdb.errors import TraceCancelled
from tracelab.gdb.extension import CrawlReply, CrawlRoot, FieldKind, RawBlock, RawField
from tracelab.gdb.mi_values import parse_gdb_struct_body
from tracelab.heap import address_space
from tracelab.heap.address_space import AddressLayout, extract_hex_address
from tracelab.heap.lifecycle import BlockState
from tracelab.inspect.arrays import typed_slice_expr
from tracelab.inspect.classifier import ClassifiedFrame
from tracelab.inspect.context import Inspectors, StepFrame
from tracelab.inspect.crawl_state import CrawlResult
from tracelab.inspect.pointer_crawler import PointerCrawler
from tracelab.inspect.snapshot_builder import build_inspectors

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
    """Answers expressions from a table; the crawler never reads raw memory."""

    def __init__(self, answers: Mapping[str, str]) -> None:
        self.answers = dict(answers)
        self.broken: dict[str, Exception] = {}
        """Expressions whose evaluation raises (a debugger failure mid-crawl)."""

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
        raise AssertionError("the crawler decodes typed values only")


def deref(struct: str, addr: str) -> str:
    return f"*(({struct} *){addr})"


class FakeExtension:
    """``-tracelab-crawl`` over the same answer table: each struct's fields as GDB prints
    them, following ``struct X *`` members (the in-GDB closure) unless released."""

    def __init__(self, evaluator: FakeEvaluator, types: TypeResolver) -> None:
        self.evaluator = evaluator
        self.types = types
        self.calls: list[list[int]] = []

    def crawl(
        self,
        roots: Sequence[CrawlRoot],
        *,
        skip: Collection[int],
        max_nodes: int,
        low_guard: int,
    ) -> CrawlReply:
        self.calls.append([root.address for root in roots])
        queue = [(r.address, r.struct_type, r.owner) for r in roots if r.address not in skip]
        seen = {address for address, _, _ in queue}
        blocks: list[RawBlock] = []
        while queue and len(blocks) < max_nodes:
            address, struct_type, owner = queue.pop(0)
            raw = self.evaluator.answers.get(deref(struct_type, f"{address:#x}"))
            fields = parse_gdb_struct_body(raw) if raw else {}
            decls = self.types.struct_fields(struct_type)
            out: list[RawField] = []
            for name, text in fields.items():
                pointee = re.fullmatch(r"(struct \w+) \*", decls.get(name, ""))
                target = extract_hex_address(text) if pointee else None
                value = int(target, 16) if target else None
                pointee_type = pointee.group(1) if pointee else None
                if (
                    value is not None
                    and pointee_type is not None
                    and value >= low_guard
                    and value not in skip
                    and value not in seen
                ):
                    seen.add(value)
                    queue.append((value, pointee_type, f"{owner}->{name}"))
                kind: FieldKind = "pointer" if pointee else "other"
                out.append(RawField(name, kind, text, value, pointee_type))
            blocks.append(RawBlock(address, struct_type, owner, bool(fields), tuple(out)))
        return CrawlReply(tuple(blocks), bool(queue))


@pytest.fixture(autouse=True, params=["mi", "extension"])
def read_path(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    """Every test runs on the legacy MI struct reads and on the in-GDB closure."""
    path: str = request.param
    monkeypatch.setitem(READ_PATH, "path", path)
    return path


READ_PATH = {"path": "mi"}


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
        extension=FakeExtension(evaluator, types) if READ_PATH["path"] == "extension" else None,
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
# glibc's tcache writes ``addr >> 12`` into the first word of a chunk it frees.
POISONED = {deref("struct Link", A): f"{{tag = {int(A, 16) >> 12}, next = 0x0}}"}


def _crawl_then_poison(ins: Inspectors, evaluator: FakeEvaluator) -> None:
    crawl(ins, {"chain": (A, "struct Link")}, step=1)
    evaluator.answers = dict(POISONED)
    crawl(ins, {"chain": (A, "struct Link")}, step=2)


def test_tracked_block_freed_out_of_sight_makes_the_ledger_inexact() -> None:
    ins, evaluator = make(CLEAN)
    ins.heap.record_allocation(A, 16, SITE)
    _crawl_then_poison(ins, evaluator)

    block = ins.heap.get(A)
    assert block is not None
    assert block.state is BlockState.FREED
    assert block.freed_via == "tcache"
    assert ins.heap.exact is False
    assert ins.heap.inexact_reason == (
        f"tracked block {A} was freed out of sight (tcache metadata)"
    )


def test_untracked_block_freed_out_of_sight_keeps_the_ledger_exact() -> None:
    ins, evaluator = make(CLEAN)
    _crawl_then_poison(ins, evaluator)

    block = ins.heap.get(A)
    assert block is not None
    assert block.state is BlockState.FREED
    assert block.freed_via == "tcache"
    assert ins.heap.exact is True


def test_the_extension_reads_a_whole_chain_in_one_call(read_path: str) -> None:
    ins, _ = make(LINKED_LIST)
    result = crawl(ins, {"head": (LIST[0], "struct Link")})
    assert result.holders == LIST_HOLDERS
    if read_path == "extension":
        assert isinstance(ins.extension, FakeExtension)
        assert ins.extension.calls == [[int(LIST[0], 16)]]
