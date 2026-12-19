"""Which pointer members the crawl follows as structs or tables (no gcc/gdb).

Only a pointer to a struct or a union leads to another card; only a pointer to such a
pointer is a table of them. Anything else (``void *``, ``enum E *``, ``int **``,
``struct Node ***``) is a word of its owner, never a block typed after its pointee.
"""

from __future__ import annotations

from pathlib import Path

from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.context import StopContext
from tracelab.analysis.scope_filter import ScopeFilter
from tracelab.config import Settings
from tracelab.contracts.snapshot import AllocationSite
from tracelab.dwarf.type_resolver import TypeResolver
from tracelab.inspect.array_reads import pointer_slice_expr
from tracelab.inspect.classifier import ClassifiedFrame
from tracelab.inspect.context import Inspectors, StepFrame
from tracelab.inspect.crawl_state import CrawlResult
from tracelab.inspect.pointer_crawler import PointerCrawler
from tracelab.inspect.snapshot_builder import build_inspectors

from .crawl_fakes import EvaluatorCrawler
from .test_crawl_words import FakeEvaluator, deref

SOURCE = """\
struct Link { int tag; struct Link *next; };
int main(void) {
    struct Link *chain = 0;
    return 0;
}
"""

LINK = "type = struct Link {\n    int tag;\n    struct Link *next;\n}"
CELL = "type = union Cell {\n    int i;\n    struct Link *next;\n}"
PTYPES = {
    "struct Link": LINK,
    "union Cell": CELL,
    "Alias": CELL,
    "enum Mode": "type = enum Mode {OFF, ON}",
    "struct Cargo": "type = struct Cargo {\n    int n;\n    void *payload;\n}",
    "struct Dial": "type = struct Dial {\n    int n;\n    enum Mode *mode;\n}",
    "struct Deep": "type = struct Deep {\n    int n;\n    struct Link ***far;\n}",
    "struct Rows": "type = struct Rows {\n    int n;\n    int **rows;\n}",
    "struct Wrap": "type = struct Wrap {\n    int n;\n    union Cell *cell;\n}",
    "struct Veil": "type = struct Veil {\n    int n;\n    Alias *cell;\n}",
    "struct Bins": "type = struct Bins {\n    int n;\n    union Cell **bins;\n}",
}

A, B, T = "0x4052a0", "0x4052c0", "0x405400"
SIZES = {"sizeof(int)": "4"}


def make(answers: dict[str, str]) -> Inspectors:
    source = CSourceIndex(SOURCE)
    evaluator = FakeEvaluator(SIZES | answers)
    types = TypeResolver(lambda name: PTYPES.get(name.strip(), ""))
    return build_inspectors(
        Settings(workspace_root=Path("/nonexistent")),
        source,
        ScopeFilter(source),
        evaluator,
        types,
        extension=EvaluatorCrawler(evaluator, types),
    )


def crawl(ins: Inspectors, roots: dict[str, tuple[str, str]]) -> CrawlResult:
    frame = ClassifiedFrame(struct_roots=roots)
    ctx = StopContext("main", 3, ("main",))
    return PointerCrawler(ins).crawl(frame, StepFrame(ctx=ctx, step=1))


def allocate(ins: Inspectors, address: str, size: int) -> None:
    site = AllocationSite(line=3, function="main", size=size, step=0)
    ins.heap.record_allocation(address, size, site)


def test_a_void_pointer_member_leaves_its_block_sized_by_the_ledger() -> None:
    """Typed ``"void"``, the block lost its ledger length for a later ``int *`` view."""
    ins = make({deref("struct Cargo", A): f"{{n = 1, payload = {T}}}"})
    allocate(ins, T, 16)
    result = crawl(ins, {"c": (A, "struct Cargo")})
    assert [node.id for node in result.graph.nodes] == [A]
    assert ins.buffer_sizes.length(T, "int", "view") == 4
    assert result.decoded[A].pointers == [int(T, 16)]  # still a word that may hold pointers


def test_an_enum_pointer_member_leaves_its_block_sized_by_the_ledger() -> None:
    ins = make({deref("struct Dial", A): f"{{n = 1, mode = {T}}}"})
    allocate(ins, T, 16)
    result = crawl(ins, {"d": (A, "struct Dial")})
    assert [node.id for node in result.graph.nodes] == [A]
    assert ins.buffer_sizes.length(T, "int", "view") == 4
    assert result.decoded[A].complete is True


def test_a_pointer_to_a_table_of_struct_pointers_is_never_read_as_the_table() -> None:
    """``struct Link ***far``: its slots are ``struct Link **``, not ``struct Link *``."""
    ins = make(
        {
            deref("struct Deep", A): f"{{n = 2, far = {T}}}",
            pointer_slice_expr(T, 2): f"{{{B}, 0x0}}",
            deref("struct Link", B): "{tag = 7, next = 0x0}",  # what misreading it would show
        }
    )
    result = crawl(ins, {"d": (A, "struct Deep")})
    assert [node.id for node in result.graph.nodes] == [A]
    assert result.graph.edges == []
    assert result.decoded[A].words == [2, int(T, 16)]


def test_a_table_of_scalar_rows_is_a_word_of_its_owner() -> None:
    """``int **rows``: no struct sits behind any slot, so nothing is read through it."""
    ins = make({deref("struct Rows", A): f"{{n = 2, rows = {T}}}"})
    result = crawl(ins, {"r": (A, "struct Rows")})
    assert [node.id for node in result.graph.nodes] == [A]
    assert result.decoded[A].pointers == [int(T, 16)]
    assert result.decoded[A].complete is True
    assert result.embedded_arrays == []


def test_a_union_pointer_member_is_still_followed() -> None:
    ins = make(
        {
            deref("struct Wrap", A): f"{{n = 1, cell = {B}}}",
            deref("union Cell", B): "{i = 5, next = 0x0}",
        }
    )
    result = crawl(ins, {"w": (A, "struct Wrap")})
    assert [(node.id, node.type) for node in result.graph.nodes] == [
        (A, "struct Wrap"),
        (B, "union Cell"),
    ]
    assert [(e.source, e.target, e.label) for e in result.graph.edges] == [(A, B, "cell")]


def test_a_pointer_to_a_union_typedef_is_still_followed() -> None:
    ins = make(
        {
            deref("struct Veil", A): f"{{n = 1, cell = {B}}}",
            deref("Alias", B): "{i = 5, next = 0x0}",
        }
    )
    result = crawl(ins, {"v": (A, "struct Veil")})
    assert [node.id for node in result.graph.nodes] == [A, B]


def test_a_table_of_union_pointers_is_still_read_slot_by_slot() -> None:
    ins = make(
        {
            deref("struct Bins", A): f"{{n = 2, bins = {T}}}",
            pointer_slice_expr(T, 2): f"{{{B}, 0x0}}",
            deref("union Cell", B): "{i = 5, next = 0x0}",
        }
    )
    result = crawl(ins, {"b": (A, "struct Bins")})
    assert [node.id for node in result.graph.nodes] == [A, B]
    assert result.holders[B] == "b->bins[0]"
