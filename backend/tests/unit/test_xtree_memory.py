"""Per-line allocation sites and totals from a real xtree memory report."""

from __future__ import annotations

from pathlib import Path

import pytest

from tracelab.contracts.audit import HeapSiteCost, HeapSummary
from tracelab.valgrind.xtree_memory import parse_xtree_memory

FIXTURES = Path(__file__).parent.parent / "fixtures"
REPORT = (FIXTURES / "valgrind" / "xtmemory_categories.kcg").read_text()
"""A real audit of ``memcheck_categories.c`` (workspace prefix replaced by ``/w``)."""
SOURCE_TEXT = (FIXTURES / "c" / "memcheck_categories.c").read_text()
SOURCE = "target.c"

XTREE = """\
# callgrind format
version: 1
creator: xtree-1
event: curB : currently allocated Bytes
events: curB  curBk  totB  totBk  totFdB  totFdBk
fl=(1) /sandbox/workspace/audit-x/target.c
fn=(1) main
10 16 1 16 1 0 0

events: curB  curBk  totB  totBk  totFdB  totFdBk
totals: 112 4 4,224 6 4112 2
"""


def line_of(text: str) -> int:
    [hit] = [n for n, line in enumerate(SOURCE_TEXT.splitlines(), start=1) if text in line]
    return hit


def sites() -> dict[int, HeapSiteCost]:
    parsed = parse_xtree_memory(REPORT, SOURCE, source=SOURCE_TEXT)
    return {site.line: site for site in parsed.sites}


def test_totals_match_previous_parser() -> None:
    events = next(line for line in REPORT.splitlines() if line.startswith("events:")).split()[1:]
    totals = next(line for line in REPORT.splitlines() if line.startswith("totals:")).split()[1:]
    by_event = dict(zip(events, map(int, totals), strict=True))
    assert parse_xtree_memory(REPORT, SOURCE).totals == HeapSummary(
        in_use_at_exit_bytes=by_event["curB"],
        in_use_at_exit_blocks=by_event["curBk"],
        total_bytes_allocated=by_event["totB"],
        total_allocs=by_event["totBk"],
        total_frees=by_event["totFdBk"],
    )


def test_sites_attribute_allocations_to_user_call_lines() -> None:
    by_line = sites()
    alloc = by_line[line_of("struct Link *link = malloc")]
    assert alloc.line == 13
    assert (alloc.total_bytes, alloc.total_blocks, alloc.cur_bytes, alloc.cur_blocks) == (
        48,
        3,
        48,
        3,
    )
    assert alloc.callees == ["malloc"]
    assert alloc.function == "make_link"
    assert alloc.file == SOURCE
    buffer = by_line[24]
    assert (buffer.total_bytes, buffer.total_blocks, buffer.cur_bytes, buffer.cur_blocks) == (
        64,
        1,
        64,
        1,
    )
    values = by_line[33]
    assert (values.total_bytes, values.total_blocks, values.cur_bytes, values.cur_blocks) == (
        16,
        1,
        0,
        0,
    )
    freed = by_line[36]
    assert (freed.freed_bytes, freed.freed_blocks, freed.callees) == (16, 1, ["free"])
    printed = by_line[38]
    assert printed.total_bytes > 0
    assert printed.cur_bytes == 0
    assert printed.callees == ["printf"]


def test_sites_are_sorted_by_bytes_then_freed_then_position() -> None:
    order = [site.line for site in parse_xtree_memory(REPORT, SOURCE, source=SOURCE_TEXT).sites]
    assert order == [38, 24, 13, 33, 36]


def test_no_site_for_user_to_user_calls_or_runtime_frames() -> None:
    by_line = sites()
    assert 21 not in by_line  # main -> make_link: the cost is charged at line 13
    assert 29 not in by_line
    assert all(site.file == SOURCE for site in by_line.values())


def test_self_cost_without_source_has_no_callee_names() -> None:
    by_line = {s.line: s for s in parse_xtree_memory(REPORT, SOURCE).sites}
    assert by_line[13].callees == []
    assert by_line[13].total_blocks == 3


def test_xtree_totals_map_columns_by_event_name() -> None:
    heap = parse_xtree_memory(XTREE, SOURCE).totals
    assert heap == HeapSummary(
        in_use_at_exit_bytes=112,
        in_use_at_exit_blocks=4,
        total_allocs=6,
        total_frees=2,
        total_bytes_allocated=4224,
    )
    reordered = XTREE.replace(
        "events: curB  curBk  totB  totBk  totFdB  totFdBk\ntotals: 112 4 4,224 6 4112 2",
        "events: totBk totFdBk curB curBk totB totFdB\ntotals: 6 2 112 4 4224 4112",
    )
    assert parse_xtree_memory(reordered, SOURCE).totals == heap


@pytest.mark.parametrize(
    "report",
    [
        "",
        "events: curB curBk totB totBk totFdB totFdBk\n",  # killed before totals
        "events: curB curBk\ntotals: 1 2\n",  # missing columns
        "events: curB curBk totB totBk totFdB totFdBk\ntotals: 1 2 3\n",  # ragged
        "events: curB curBk totB totBk totFdB totFdBk\ntotals: (nu",  # cut "(null)"
        # "(null)" claims no allocation, so it never stands beside cost records.
        "events: curB curBk totB totBk totFdB totFdBk\nfl=(1) /w/target.c\nfn=(1) main\n"
        "3 16 1 16 1 0 0\ntotals: (null)\n",
    ],
)
def test_partial_xtree_reports_yield_none(report: str) -> None:
    assert parse_xtree_memory(report, SOURCE).totals is None


def test_null_totals_mean_no_heap_allocation() -> None:
    """Valgrind's own report for a program that never allocates (``int main(void)``)."""
    report = (
        "# callgrind format\nversion: 1\ncreator: xtree-1\npositions: line\n"
        "event: curB : currently allocated Bytes\n"
        "events: curB  curBk  totB  totBk  totFdB  totFdBk \ntotals: (null)\n"
    )
    parsed = parse_xtree_memory(report, SOURCE)
    assert parsed.totals == HeapSummary()
    assert parsed.sites == []


def test_the_source_is_numbered_like_gcc_numbers_it() -> None:
    """A form feed is no line break: line 10 is the ``malloc`` line, whose cost is its own."""
    source = "\f\n" + "\n" * 8 + "char *p = malloc(16);\n"
    memory = parse_xtree_memory(XTREE, SOURCE, source=source)
    assert [(site.line, site.callees) for site in memory.sites] == [(10, ["malloc"])]


@pytest.mark.parametrize(
    "line_10",
    [
        "char *p = malloc(16); /* was calloc(16, 1) */",
        "char *p = malloc(16); // not realloc(p, 16)",
        'char *p = malloc(16); puts("free(p) later");',
        "/* kept for later:\n free(q); */ char *p = malloc(16); char c = '(';",
    ],
)
def test_allocator_names_in_comments_and_literals_are_no_callees(line_10: str) -> None:
    """Only the call the code makes names the hidden allocator, not the text beside it."""
    source = "\n" * (9 - line_10.count("\n")) + line_10 + "\n"
    memory = parse_xtree_memory(XTREE, SOURCE, source=source)
    assert [(site.line, site.callees) for site in memory.sites] == [(10, ["malloc"])]


def test_old_mac_line_ends_inside_a_comment_keep_the_numbering() -> None:
    """A lone ``\\r`` ends a line for gcc even inside a comment."""
    source = "/* a\rb */\r" + "\r" * 7 + "char *p = malloc(16);\r"
    memory = parse_xtree_memory(XTREE, SOURCE, source=source)
    assert [(site.line, site.callees) for site in memory.sites] == [(10, ["malloc"])]


@pytest.mark.parametrize(
    "line_10",
    [
        "char *p = malloc(16); ops->free(q);",
        "char *p = malloc(16); pool.free(q);",
        "char *p = malloc(16); ops->calloc(1, 2); pool.realloc(q, 4);",
    ],
)
def test_member_functions_named_like_allocators_are_no_callees(line_10: str) -> None:
    """``ops->free(q)`` calls through a struct member, not the libc ``free`` Valgrind hides."""
    memory = parse_xtree_memory(XTREE, SOURCE, source="\n" * 9 + line_10 + "\n")
    assert [(site.line, site.callees) for site in memory.sites] == [(10, ["malloc"])]
