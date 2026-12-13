"""The generic Callgrind-format reader on small synthetic profiles."""

from __future__ import annotations

from tracelab.valgrind.callgrind import CallCost, CostLine, parse_callgrind

HEADER = "# callgrind format\nversion: 1\npositions: line\nevents: A B\n"


def test_name_compression_and_references() -> None:
    profile = parse_callgrind(
        HEADER + "fl=(1) /w/a.c\nfn=(1) main\n3 1 2\n"
        "fl=(2) /lib/b.c\nfn=(2) helper\n9 4 0\n"
        "fl=(1)\nfn=(1)\n5 7 7\n"
    )
    assert profile.events == ("A", "B")
    assert profile.self_costs == (
        CostLine("/w/a.c", "main", 3, (1, 2)),
        CostLine("/lib/b.c", "helper", 9, (4, 0)),
        CostLine("/w/a.c", "main", 5, (7, 7)),
    )


def test_calls_line_binds_next_cost_line() -> None:
    profile = parse_callgrind(
        HEADER + "fl=(1) /w/a.c\nfn=(1) main\n"
        "cfi=(2) /lib/m.c\ncfn=(2) malloc\ncalls=1 40\n12 16 1\n"
        "13 5 5\n"
    )
    assert profile.calls == (CallCost("/w/a.c", "main", 12, "/lib/m.c", "malloc", (16, 1), 1),)
    assert profile.self_costs == (CostLine("/w/a.c", "main", 13, (5, 5)),)


def test_call_without_cfi_targets_the_callers_file() -> None:
    profile = parse_callgrind(
        HEADER + "fl=(1) /w/a.c\nfn=(1) main\ncfn=(2) make\ncalls=1 9\n4 1 1\n"
    )
    assert profile.calls == (CallCost("/w/a.c", "main", 4, "/w/a.c", "make", (1, 1), 1),)


def test_relative_positions() -> None:
    profile = parse_callgrind(HEADER + "fl=(1) /w/a.c\nfn=(1) f\n10 1\n+2 1\n-5 1\n* 1\n")
    assert [c.line for c in profile.self_costs] == [10, 12, 7, 7]


def test_missing_costs_are_zero() -> None:
    profile = parse_callgrind(HEADER + "fl=(1) /w/a.c\nfn=(1) f\n10\n11 3\n")
    assert [c.costs for c in profile.self_costs] == [(0, 0), (3, 0)]


def test_truncated_tail_keeps_previous_records() -> None:
    profile = parse_callgrind(
        HEADER + "fl=(1) /w/a.c\nfn=(1) f\n10 1 1\n\ncfn=(2) g\ncalls=1 3\n11 2 x"
    )
    assert profile.self_costs == (CostLine("/w/a.c", "f", 10, (1, 1)),)
    assert profile.calls == ()
    assert profile.totals is None
    assert profile.ended is False


def test_inline_file_switch_applies_to_cost_lines() -> None:
    profile = parse_callgrind(
        HEADER + "fl=(1) /w/a.c\nfn=(1) f\n1 1\nfi=(2) /w/inc.h\n2 1\nfe=(1)\n3 1\n"
    )
    assert [(c.file, c.line) for c in profile.self_costs] == [
        ("/w/a.c", 1),
        ("/w/inc.h", 2),
        ("/w/a.c", 3),
    ]


def test_blank_lines_keep_context_and_totals_are_read() -> None:
    profile = parse_callgrind(HEADER + "fl=(1) /w/a.c\nfn=(1) f\n\n1 1 1\n\ntotals: 4,224 2\n")
    assert profile.self_costs == (CostLine("/w/a.c", "f", 1, (1, 1)),)
    assert profile.totals == (4224, 2)


def test_summary_header_counts_as_totals_but_not_as_the_end() -> None:
    profile = parse_callgrind(HEADER + "summary: 3 4\n")
    assert profile.totals == (3, 4)
    assert profile.ended is False
    assert parse_callgrind(HEADER + "summary: 3 4\ntotals: 3 4\n").ended is True


def test_line_column_is_found_among_several_positions() -> None:
    text = "positions: instr line\nevents: A\nfl=(1) /w/a.c\nfn=(1) f\n0x10 7 2\n"
    assert parse_callgrind(text).self_costs == (CostLine("/w/a.c", "f", 7, (2,)),)


def test_call_count_is_kept() -> None:
    profile = parse_callgrind(
        HEADER + "fl=(1) /w/a.c\nfn=(1) main\ncfn=(2) g\ncalls=7 40\n12 16 1\n"
    )
    assert profile.calls[0].count == 7


def test_desc_headers_are_kept() -> None:
    profile = parse_callgrind(
        "desc: I1 cache: 32768 B, 64 B, 8-way associative\n"
        "desc: Trigger: Program termination\n" + HEADER
    )
    assert profile.descs == (
        "I1 cache: 32768 B, 64 B, 8-way associative",
        "Trigger: Program termination",
    )


def test_object_specs_are_ignored() -> None:
    plain = HEADER + "fl=(1) /w/a.c\nfn=(1) main\n3 1 2\ncfn=(2) g\ncalls=2 9\n4 5 5\n"
    with_objects = (
        HEADER + "ob=(2) /usr/lib/libc.so.6\nfl=(1) /w/a.c\nfn=(1) main\n3 1 2\n"
        "cob=(3) ???\ncfn=(2) g\ncalls=2 9\n4 5 5\n"
    )
    a, b = parse_callgrind(plain), parse_callgrind(with_objects)
    assert a.self_costs == b.self_costs
    assert a.calls == b.calls


def test_function_after_an_inlined_block_keeps_the_inline_file() -> None:
    """Callgrind writes ``fl=`` before ``fn=`` only when the file in effect changes, and
    ``callgrind_annotate`` reads ``fi=`` as the file of every later cost line until the
    next ``fl=`` / ``fi=`` / ``fe=``: a ``fn=`` alone does not reset it."""
    profile = parse_callgrind(
        HEADER + "fl=(1) /w/a.c\nfn=(1) foo\n1 1\nfi=(2) /w/inc.h\n2 1\nfn=(2) bar\n7 1\n"
    )
    assert [(c.file, c.function, c.line) for c in profile.self_costs] == [
        ("/w/a.c", "foo", 1),
        ("/w/inc.h", "foo", 2),
        ("/w/inc.h", "bar", 7),
    ]


def test_empty_totals_and_summary_are_ignored() -> None:
    profile = parse_callgrind(HEADER + "summary:\nfl=(1) /w/a.c\nfn=(1) f\n1 1\ntotals:\n")
    assert profile.totals is None
    assert profile.ended is False


def test_call_with_an_unreadable_position_does_not_bind_the_next_line() -> None:
    profile = parse_callgrind(
        HEADER + "fl=(1) /w/a.c\nfn=(1) main\ncfi=(2) /lib/m.c\ncfn=(2) malloc\n"
        "calls=1 40\n12x 16 1\n3 100\ncfn=(3) g\ncalls=1 9\n4 1 1\n"
    )
    assert profile.self_costs == (CostLine("/w/a.c", "main", 3, (100, 0)),)
    # The dropped call's ``cfi=`` does not carry over to the next call.
    assert profile.calls == (CallCost("/w/a.c", "main", 4, "/w/a.c", "g", (1, 1), 1),)


def test_call_with_too_few_columns_does_not_bind_the_next_line() -> None:
    text = (
        "positions: instr line\nevents: A\nfl=(1) /w/a.c\nfn=(1) f\n"
        "cfi=(2) /lib/m.c\ncfn=(2) g\ncalls=1 0x40 9\n0x10\n0x11 7 2\n"
    )
    profile = parse_callgrind(text)
    assert profile.self_costs == (CostLine("/w/a.c", "f", 7, (2,)),)
    assert profile.calls == ()


def test_malformed_call_costs_drop_the_callee_file() -> None:
    profile = parse_callgrind(
        HEADER + "fl=(1) /w/a.c\nfn=(1) main\ncfi=(2) /lib/m.c\ncfn=(2) malloc\n"
        "calls=1 40\n12 x 1\ncfn=(3) g\ncalls=1 9\n4 1 1\n"
    )
    assert profile.calls == (CallCost("/w/a.c", "main", 4, "/w/a.c", "g", (1, 1), 1),)
