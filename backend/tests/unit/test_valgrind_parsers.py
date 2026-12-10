"""Memcheck XML / text parsers, report renderer and runner helpers (no valgrind needed)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tracelab.config import Settings
from tracelab.contracts.audit import HeapSummary, LeakSummary, ValgrindFrame
from tracelab.valgrind.report import render_report
from tracelab.valgrind.runner import (
    MEMCHECK_FLAGS,
    TRUNCATION_MARKER,
    _Artifacts,
    clean_valgrind_log,
    memcheck_argv,
    read_capped,
)
from tracelab.valgrind.text_summary import (
    parse_text_summary,
    parse_xtree_totals,
    strip_pid_prefixes,
)
from tracelab.valgrind.xml_parser import MAX_DIAGNOSTICS, parse_int, parse_memcheck_xml

VALGRIND_FIXTURES = Path(__file__).parent.parent / "fixtures" / "valgrind"
SAMPLE = (VALGRIND_FIXTURES / "memcheck.xml").read_text()
AUX_SAMPLE = (VALGRIND_FIXTURES / "memcheck_aux.xml").read_text()
"""A real Memcheck run of ``leak_and_uaf.c`` (sandbox path prefix replaced by ``/w``)."""
LEAK_AND_UAF = (VALGRIND_FIXTURES.parent / "c" / "leak_and_uaf.c").read_text()


def line_of(source: str, text: str) -> int:
    hits = [n for n, line in enumerate(source.splitlines(), start=1) if text in line]
    assert len(hits) == 1, f"{text!r} found on lines {hits}"
    return hits[0]


def user_lines(frames: list[ValgrindFrame]) -> list[int]:
    return [f.line for f in frames if f.is_user_code]


SOURCE = "target.c"

CLASSIC_LOG = """\
==96482== HEAP SUMMARY:
==96482==     in use at exit: 1,112 bytes in 4 blocks
==96482==   total heap usage: 6 allocs, 2 frees, 4,224 bytes allocated
==96482==
==96482== LEAK SUMMARY:
==96482==    definitely lost: 16 bytes in 1 blocks
==96482==    indirectly lost: 16 bytes in 1 blocks
==96482==      possibly lost: 64 bytes in 1 blocks
==96482==    still reachable: 1,016 bytes in 1 blocks
==96482==         suppressed: 0 bytes in 0 blocks
==96482==
==96482== ERROR SUMMARY: 3 errors from 3 contexts (suppressed: 0 from 0)
"""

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


# ------------------------------------------------------------------ XML parser
def test_parses_all_four_leak_categories_and_invalid_accesses() -> None:
    parsed = parse_memcheck_xml(SAMPLE, SOURCE)
    assert parsed.complete
    kinds = [d.kind for d in parsed.diagnostics]
    assert kinds == [
        "InvalidRead",
        "InvalidWrite",
        "Leak_StillReachable",
        "Leak_IndirectlyLost",
        "Leak_DefinitelyLost",
        "Leak_PossiblyLost",
    ]
    leaks = parsed.leak_summary
    assert (leaks.still_reachable_bytes, leaks.still_reachable_blocks) == (16, 1)
    assert (leaks.indirectly_lost_bytes, leaks.indirectly_lost_blocks) == (16, 1)
    assert (leaks.possibly_lost_bytes, leaks.possibly_lost_blocks) == (64, 1)


def test_definitely_lost_summary_counts_only_direct_bytes() -> None:
    parsed = parse_memcheck_xml(SAMPLE, SOURCE)
    record = next(d for d in parsed.diagnostics if d.kind == "Leak_DefinitelyLost")
    assert record.bytes_leaked == 1032  # the record keeps the full total
    assert parsed.leak_summary.definitely_lost_bytes == 1016  # indirect bytes not counted twice
    assert parsed.leak_summary.definitely_lost_blocks == 2


def test_invalid_read_fields_and_auxwhat() -> None:
    read = parse_memcheck_xml(SAMPLE, SOURCE).diagnostics[0]
    assert read.id == "0x0"
    assert read.what == "Invalid read of size 4"
    assert (read.file, read.line, read.function) == ("target.c", 17, "main")
    assert [a.text for a in read.aux] == [
        "Address 0x4ac6090 is 0 bytes inside a block of size 16 free'd",
        "Block was alloc'd at",
    ]
    assert [f.fn for f in read.stack] == ["main"]  # only the primary stack is kept
    assert read.stack[0].is_user_code


def test_primary_location_is_first_user_frame_and_xauxwhat_is_read() -> None:
    write = parse_memcheck_xml(SAMPLE, SOURCE).diagnostics[1]
    assert write.kind == "InvalidWrite"
    assert [f.is_user_code for f in write.stack] == [False, True, True]
    assert (write.function, write.line) == ("fill", 35)
    assert [a.text for a in write.aux] == [
        "Address 0x4ac61c0 is 0 bytes after a block of size 16 alloc'd"
    ]


def test_error_counts_become_occurrences() -> None:
    by_id = {d.id: d for d in parse_memcheck_xml(SAMPLE, SOURCE).diagnostics}
    assert by_id["0x0"].occurrences == 3
    assert by_id["0x1"].occurrences == 1
    assert by_id["0x4"].occurrences == 1  # leaks are not listed in <errorcounts>


def test_user_frames_match_by_basename_or_path_suffix() -> None:
    xml = SAMPLE.replace("<file>target.c</file>", "<file>/abs/dir/target.c</file>", 1)
    xml = xml.replace("<file>vg_replace_malloc.c</file>", "<file>not_target.c</file>", 1)
    read = parse_memcheck_xml(xml, SOURCE).diagnostics[0]
    assert read.stack[0].is_user_code


def test_frame_without_user_code_falls_back_to_first_frame() -> None:
    xml = """<valgrindoutput><error><unique>0x9</unique><kind>InvalidFree</kind>
    <what>Invalid free()</what><stack><frame><ip>0x1</ip><fn>free</fn>
    <file>vg_replace_malloc.c</file><line>989</line></frame><frame><ip>0x2</ip></frame>
    </stack></error></valgrindoutput>"""
    diag = parse_memcheck_xml(xml, SOURCE).diagnostics[0]
    assert (diag.function, diag.file, diag.line) == ("free", "vg_replace_malloc.c", 989)
    assert diag.stack[1].fn == "??"


@pytest.mark.parametrize("cut", range(0, len(SAMPLE), 37))
def test_truncated_xml_keeps_every_complete_record(cut: int) -> None:
    truncated = SAMPLE[:cut]
    parsed = parse_memcheck_xml(truncated, SOURCE)
    assert not parsed.complete
    expected = truncated.count("</error>")
    assert len(parsed.diagnostics) == expected
    full = parse_memcheck_xml(SAMPLE, SOURCE).diagnostics
    for got, want in zip(parsed.diagnostics, full, strict=False):
        assert (got.id, got.kind, got.line) == (want.id, want.kind, want.line)


def test_truncation_right_after_an_error_keeps_it() -> None:
    cut = SAMPLE.index("</error>") + len("</error>")
    parsed = parse_memcheck_xml(SAMPLE[:cut], SOURCE)
    assert [d.kind for d in parsed.diagnostics] == ["InvalidRead"]


def test_aux_notes_keep_their_stacks() -> None:
    read = parse_memcheck_xml(AUX_SAMPLE, SOURCE).diagnostics[0]
    assert read.kind == "InvalidRead"
    freed, allocated = read.aux
    assert freed.text.startswith("Address")
    assert freed.text.endswith("free'd")
    assert user_lines(freed.stack) == [line_of(LEAK_AND_UAF, "free(gone);")]
    assert freed.stack[0].fn == "free"
    assert allocated.text == "Block was alloc'd at"
    assert user_lines(allocated.stack) == [line_of(LEAK_AND_UAF, "struct Cell *gone = malloc")]


def test_primary_stack_unchanged() -> None:
    read = parse_memcheck_xml(AUX_SAMPLE, SOURCE).diagnostics[0]
    assert (read.function, read.line) == ("main", line_of(LEAK_AND_UAF, "gone->id;"))
    assert [f.fn for f in read.stack] == ["main"]


def test_aux_without_stack_has_empty_stack() -> None:
    read = parse_memcheck_xml(SAMPLE, SOURCE).diagnostics[0]
    assert [f.fn for f in read.aux[0].stack] == ["free"]
    assert read.aux[-1].text == "Block was alloc'd at"
    assert read.aux[-1].stack == []
    write = parse_memcheck_xml(SAMPLE, SOURCE).diagnostics[1]
    assert write.aux[0].stack == []  # an <xauxwhat> with no stack after it


def test_truncated_xml_keeps_completed_aux() -> None:
    # A complete UAF record followed by a copy cut inside its second aux <stack>.
    start, end = AUX_SAMPLE.index("<error>"), AUX_SAMPLE.index("</error>") + len("</error>")
    record = AUX_SAMPLE[start:end]
    cut = record.index("<stack>", record.index("Block was alloc'd at")) + len("<stack><frame>")
    truncated = AUX_SAMPLE[:end] + record.replace("0x0", "0x7")[:cut]
    parsed = parse_memcheck_xml(truncated, SOURCE)
    assert not parsed.complete
    [read] = parsed.diagnostics
    assert [len(a.stack) for a in read.aux] == [2, 2]


def test_report_prints_each_aux_followed_by_its_frames() -> None:
    parsed = parse_memcheck_xml(AUX_SAMPLE, SOURCE)
    heap = HeapSummary(total_allocs=2, total_frees=1, total_bytes_allocated=32)
    report = render_report(parsed.diagnostics, heap, parsed.leak_summary)
    lines = report.splitlines()
    freed = next(i for i, line in enumerate(lines) if line.endswith("free'd"))
    assert lines[freed + 1].startswith("   at 0x488C9EF: free (vg_replace_malloc.c:989)")
    assert lines[freed + 2].startswith("   by 0x4011B1: main (target.c:16)")
    allocated = lines.index(" Block was alloc'd at")
    assert lines[allocated + 1].startswith("   at 0x48898A8: malloc")
    assert lines[allocated + 2].startswith("   by 0x40118B: main (target.c:13)")
    assert parse_text_summary(report) == (heap, parsed.leak_summary)


@pytest.mark.parametrize("raw", ["", "   \n", "not xml at all", "<valgrindoutput><err"])
def test_empty_or_garbage_input_yields_nothing(raw: str) -> None:
    parsed = parse_memcheck_xml(raw, SOURCE)
    assert parsed.diagnostics == []
    assert parsed.leak_summary == LeakSummary()


def test_documents_with_a_dtd_are_rejected() -> None:
    bomb = (
        '<?xml version="1.0"?><!DOCTYPE v [<!ENTITY a "aaaaaaaa">'
        '<!ENTITY b "&a;&a;&a;&a;">]><valgrindoutput><error><kind>&b;</kind>'
        "</error></valgrindoutput>"
    )
    assert parse_memcheck_xml(bomb, SOURCE).diagnostics == []


def test_diagnostic_list_is_capped() -> None:
    record = "<error><unique>0x{i:x}</unique><kind>InvalidRead</kind><what>r</what></error>"
    body = "".join(record.format(i=i) for i in range(MAX_DIAGNOSTICS + 7))
    parsed = parse_memcheck_xml(f"<valgrindoutput>{body}</valgrindoutput>", SOURCE)
    assert len(parsed.diagnostics) == MAX_DIAGNOSTICS
    assert parsed.dropped == 7


@pytest.mark.parametrize(
    ("raw", "value"), [("4,128", 4128), (" 12 ", 12), ("", 0), (None, 0), ("x", 0)]
)
def test_parse_int(raw: str | None, value: int) -> None:
    assert parse_int(raw) == value


# ------------------------------------------------------------------ text parsers
def test_xtree_totals_map_columns_by_event_name() -> None:
    heap = parse_xtree_totals(XTREE)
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
    assert parse_xtree_totals(reordered) == heap


@pytest.mark.parametrize(
    "report",
    [
        "",
        "events: curB curBk totB totBk totFdB totFdBk\n",  # killed before totals
        "events: curB curBk\ntotals: 1 2\n",  # missing columns
        "events: curB curBk totB totBk totFdB totFdBk\ntotals: 1 2 3\n",  # ragged
    ],
)
def test_partial_xtree_reports_yield_none(report: str) -> None:
    assert parse_xtree_totals(report) is None


def test_classic_text_summary() -> None:
    heap, leaks = parse_text_summary(CLASSIC_LOG)
    assert heap == HeapSummary(
        in_use_at_exit_bytes=1112,
        in_use_at_exit_blocks=4,
        total_allocs=6,
        total_frees=2,
        total_bytes_allocated=4224,
    )
    assert leaks == LeakSummary(
        definitely_lost_bytes=16,
        definitely_lost_blocks=1,
        indirectly_lost_bytes=16,
        indirectly_lost_blocks=1,
        possibly_lost_bytes=64,
        possibly_lost_blocks=1,
        still_reachable_bytes=1016,
        still_reachable_blocks=1,
    )


def test_text_summary_absent() -> None:
    assert parse_text_summary("Memcheck, a memory error detector\n") == (None, None)


def test_strip_pid_prefixes() -> None:
    assert strip_pid_prefixes("==12== a\n==12==    b\n") == "a\n   b"


# ------------------------------------------------------------------ report
def test_report_round_trips_through_the_text_parser() -> None:
    parsed = parse_memcheck_xml(SAMPLE, SOURCE)
    heap = parse_xtree_totals(XTREE)
    assert heap is not None
    report = render_report(parsed.diagnostics, heap, parsed.leak_summary, preamble="warn: x")
    assert report.startswith("warn: x\n")
    assert "Invalid read of size 4\n   at 0x4011B6: main (target.c:17)\n Address" in report
    assert "   by 0x401227: fill (target.c:35)" in report
    assert report.rstrip().endswith("ERROR SUMMARY: 4 errors from 2 contexts")
    assert parse_text_summary(report) == (heap, parsed.leak_summary)


def test_clean_report_says_no_leaks() -> None:
    report = render_report([], HeapSummary(total_allocs=1, total_frees=1), LeakSummary())
    assert "All heap blocks were freed -- no leaks are possible" in report
    assert "LEAK SUMMARY" not in report
    assert report.endswith("ERROR SUMMARY: 0 errors from 0 contexts")


# ------------------------------------------------------------------ runner helpers
def test_memcheck_argv_is_prlimit_wrapped_and_single_pass(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, valgrind_address_space_bytes=123456789)
    artifacts = _Artifacts.in_dir(tmp_path, "42\n")
    argv = memcheck_argv(tmp_path / "target", artifacts, settings)
    assert argv[0] == "prlimit"
    assert "--as=123456789" in argv
    assert argv.count("valgrind") == 1
    tail = argv[argv.index("valgrind") + 1 :]
    assert tail[: len(MEMCHECK_FLAGS)] == list(MEMCHECK_FLAGS)
    assert f"--xml-file={artifacts.xml}" in tail
    assert f"--log-file={artifacts.log}" in tail
    assert f"--xtree-memory-file={artifacts.xtree}" in tail
    assert tail[-1] == str(tmp_path / "target")
    assert artifacts.stdin is not None
    assert artifacts.stdin.read_text() == "42\n"


def test_no_stdin_file_without_input(tmp_path: Path) -> None:
    assert _Artifacts.in_dir(tmp_path, None).stdin is None
    assert _Artifacts.in_dir(tmp_path, "").stdin is None


def test_read_capped(tmp_path: Path) -> None:
    path = tmp_path / "out.txt"
    path.write_bytes(b"abcdef")
    assert read_capped(path, 10) == "abcdef"
    assert read_capped(path, 6) == "abcdef"
    assert read_capped(path, 3) == "abc" + TRUNCATION_MARKER
    assert read_capped(tmp_path / "missing", 3) == ""
    path.write_bytes(b"\xff\xfeok")
    assert read_capped(path, 10).endswith("ok")


def test_clean_valgrind_log_hides_sandbox_paths(tmp_path: Path) -> None:
    raw = (
        f"==7== Warning: noted but unhandled ioctl in {tmp_path}/target\n"
        f"==7== xtree memory report: {tmp_path}/xtmemory.kcg\n"
    )
    assert clean_valgrind_log(raw, tmp_path) == "Warning: noted but unhandled ioctl in target"
