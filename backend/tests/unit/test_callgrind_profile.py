"""Reducing a Callgrind profile into wire rows (no valgrind needed)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tracelab.contracts.profile import FunctionCost, LineCost, ProfileCosts
from tracelab.valgrind.callgrind import parse_callgrind
from tracelab.valgrind.profile import (
    CACHE_GEOMETRY,
    MAX_PROFILE_FUNCTIONS,
    ProfileReduction,
    parse_cache_geometry,
    reduce_profile,
)

FIXTURES = Path(__file__).parent.parent / "fixtures" / "valgrind"
SOURCE = "target.c"
CACHE_DESCS = (
    "I1 cache: 32768 B, 64 B, 8-way associative",
    "D1 cache: 32768 B, 64 B, 8-way associative",
    "LL cache: 8388608 B, 64 B, 16-way associative",
)


def _reduce(body: str, events: str = "Ir", totals: str | None = None) -> ProfileReduction:
    text = f"positions: line\nevents: {events}\n{body}"
    if totals is not None:
        text += f"\ntotals: {totals}\n"
    return reduce_profile(parse_callgrind(text), SOURCE)


def _fn(r: ProfileReduction, name: str) -> FunctionCost:
    return next(f for f in r.functions if f.name == name)


def _within(costs: ProfileCosts, bound: ProfileCosts) -> bool:
    return all(v <= getattr(bound, k) for k, v in costs.model_dump().items())


def _rows(r: ProfileReduction) -> list[FunctionCost | LineCost]:
    return [*r.functions, *r.lines]


def test_costs_map_by_event_name() -> None:
    r = _reduce("fl=(1) /w/target.c\nfn=(1) main\n3 5 7 9\n", events="Dr Foo Ir", totals="5 7 9")
    assert r.lines[0].self_cost == ProfileCosts(ir=9, dr=5)
    assert r.totals == ProfileCosts(ir=9, dr=5)


def test_line_self_and_inclusive() -> None:
    r = _reduce(
        "fl=(1) /w/target.c\nfn=(1) main\n7 10\n"
        "cfi=(2) /lib/printf.c\ncfn=(2) printf\ncalls=1 1\n7 90\n"
        "fl=(2)\nfn=(2)\n1 90\n",
        totals="100",
    )
    (line,) = r.lines
    assert (line.file, line.line, line.function, line.calls) == (SOURCE, 7, "main", 1)
    assert (line.self_cost.ir, line.inclusive_cost.ir) == (10, 100)


def test_function_rows_split_user_and_library() -> None:
    r = _reduce(
        "fl=(1) /w/target.c\nfn=(1) main\n7 10\n8 5\n"
        "cfi=(2) /lib/printf.c\ncfn=(2) printf\ncalls=2 1\n7 90\n"
        "fl=(2)\nfn=(2)\n1 90\n",
        totals="105",
    )
    printf, main = _fn(r, "printf"), _fn(r, "main")
    assert (printf.is_user, printf.file, printf.calls) == (False, "", 2)
    assert (main.is_user, main.file) == (True, SOURCE)
    assert main.inclusive_cost.ir == 105
    assert r.user_self.ir == 15 == sum(line.self_cost.ir for line in r.lines)


RECURSIVE = (
    # Callgrind names deeper recursion levels fn'2: only calls to the bare name are
    # outermost activations, whose inclusive costs never overlap.
    "fl=(1) /w/target.c\nfn=(1) main\n20 2\ncfn=(2) fib\ncalls=1 5\n20 50\n"
    "fn=(2)\n5 4\ncfn=(3) fib'2\ncalls=2 5\n5 46\n"
    "fn=(3)\n5 30\ncfn=(3)\ncalls=4 5\n5 70\n"
)


def test_self_recursion_is_not_double_counted() -> None:
    r = _reduce(RECURSIVE, totals="52")
    fib = _fn(r, "fib")
    assert fib.self_cost.ir == 34
    assert fib.calls == 7
    assert fib.inclusive_cost.ir == 50 <= r.totals.ir
    (line5,) = [ln for ln in r.lines if ln.line == 5]
    assert line5.self_cost.ir == 34
    assert line5.calls == 6
    assert line5.inclusive_cost.ir <= fib.inclusive_cost.ir


MUTUAL = (
    "fl=(1) /w/target.c\nfn=(1) main\n30 2\ncfn=(2) is_even\ncalls=1 10\n30 40\n"
    "fn=(2)\n10 3\ncfn=(3) is_odd\ncalls=1 14\n11 37\n"
    "fn=(3)\n14 3\ncfn=(4) is_even'2\ncalls=1 10\n15 34\n"
    "fn=(4)\n10 15\ncfn=(5) is_odd'2\ncalls=5 14\n11 400\n"
    "fn=(5)\n14 15\ncfn=(4)\ncalls=4 10\n15 380\n"
)


def test_mutual_recursion_never_exceeds_totals() -> None:
    r = _reduce(MUTUAL, totals="42")
    even, odd = _fn(r, "is_even"), _fn(r, "is_odd")
    assert (even.inclusive_cost.ir, odd.inclusive_cost.ir) == (40, 37)
    assert (even.calls, odd.calls) == (6, 6)
    for row in _rows(r):
        assert _within(row.inclusive_cost, r.totals), row
        assert _within(row.self_cost, row.inclusive_cost), row


def test_recursion_without_an_entry_edge_is_clamped_to_totals() -> None:
    # A dump cut while the cycle is still running has no outermost call edge yet.
    body = MUTUAL.split("fn=(2)\n", 1)[1]
    r = _reduce("fl=(1) /w/target.c\nfn=(2) is_even\n" + body, totals="42")
    for row in _rows(r):
        assert _within(row.inclusive_cost, r.totals), row


def test_function_cap_keeps_every_user_function() -> None:
    library = "".join(f"fl=(9) /lib/x.c\nfn=lib{i}\n1 {i + 1}\n" for i in range(70))
    user = "".join(f"fl=(1) /w/target.c\nfn=user{i}\n{i + 1} 1\n" for i in range(3))
    r = _reduce(library + user)
    assert len(r.functions) == MAX_PROFILE_FUNCTIONS
    assert {f.name for f in r.functions if f.is_user} == {"user0", "user1", "user2"}
    assert r.functions_dropped == 9
    assert next(f.name for f in r.functions if not f.is_user) == "lib69"


def test_missing_totals_marks_incomplete() -> None:
    r = _reduce("fl=(1) /w/target.c\nfn=(1) main\n3 4\nfl=(2) /lib/a.c\nfn=(2) f\n1 6\n")
    assert r.complete is False
    assert r.totals.ir == 10
    assert _reduce("fl=(1) /w/target.c\nfn=(1) main\n3 4\n", totals="4").complete is True


def test_cache_geometry_from_desc() -> None:
    assert parse_cache_geometry((*CACHE_DESCS, "Trigger: Program termination")) == CACHE_GEOMETRY
    assert parse_cache_geometry(("I1 cache: ", "D1 cache: ", "LL cache: ")) is None
    assert parse_cache_geometry(CACHE_DESCS[:2]) is None
    assert parse_cache_geometry(()) is None
    assert [(lv.name, lv.size_bytes, lv.associativity) for lv in CACHE_GEOMETRY.levels] == [
        ("I1", 32768, 8),
        ("D1", 32768, 8),
        ("LL", 8388608, 16),
    ]


def test_real_recursion_profile() -> None:
    """Ir-only run of ``profile_recursion.c`` (fib(20), is_even(501), sum_to(1000))."""
    profile = parse_callgrind((FIXTURES / "callgrind_ir.kcg").read_text())
    r = reduce_profile(profile, SOURCE)
    assert parse_cache_geometry(profile.descs) is None
    assert profile.totals is not None
    assert r.complete
    assert r.totals.ir == profile.totals[0]
    assert _fn(r, "main").inclusive_cost.ir == r.totals.ir
    fib = _fn(r, "fib")
    assert fib.calls == 21891
    assert fib.inclusive_cost.ir == 361198
    assert _fn(r, "is_odd").inclusive_cost.ir == 6509
    assert {f.name for f in r.functions if f.is_user} == {
        "main",
        "fib",
        "is_even",
        "is_odd",
        "sum_to",
    }
    assert all(ln.file == SOURCE for ln in r.lines)
    assert sum(ln.self_cost.ir for ln in r.lines) == r.user_self.ir
    for row in _rows(r):
        assert _within(row.inclusive_cost, r.totals), row
    assert not any(f.name.endswith("'2") for f in r.functions)


def test_real_cache_profile() -> None:
    """Cache-simulated run of ``profile_cache_traversal.c`` (2048x2048 int matrix)."""
    profile = parse_callgrind((FIXTURES / "callgrind_cache.kcg").read_text())
    r = reduce_profile(profile, SOURCE)
    assert parse_cache_geometry(profile.descs) == CACHE_GEOMETRY
    assert profile.totals is not None
    assert r.complete
    assert r.totals.ir == profile.totals[0]
    rows, cols = _fn(r, "by_rows").self_cost, _fn(r, "by_cols").self_cost
    assert cols.d1mr > 10 * rows.d1mr
    assert cols.dlmr > 10 * rows.dlmr
    assert rows.ir == cols.ir


def _without_entry_into_main(text: str) -> str:
    """Drop the ``(below main) -> main`` call, as a dump cut before it was written."""
    main_id = re.search(r"^fn=(\(\d+\)) main$", text, re.MULTILINE)
    assert main_id is not None
    pattern = rf"^cob=.*\ncfi=.*\ncfn={re.escape(main_id.group(1))}\ncalls=.*\n.*\n"
    stripped, removed = re.subn(pattern, "", text, flags=re.MULTILINE)
    assert removed == 1
    return stripped


@pytest.mark.parametrize("fixture", ["callgrind_ir.kcg", "callgrind_cache.kcg"])
def test_main_without_a_recorded_caller_falls_back_to_totals(fixture: str) -> None:
    """Valgrind 3.25 always records ``(below main) -> main`` (also on SIGTERM, exit(),
    SIGSEGV and abort()); only a cut dump loses it. Under ``--toggle-collect=main`` the
    fallback, main's self cost plus its outermost calls, is then exactly the totals."""
    text = (FIXTURES / fixture).read_text()
    entered = reduce_profile(parse_callgrind(text), SOURCE)
    fallback = reduce_profile(parse_callgrind(_without_entry_into_main(text)), SOURCE)
    assert _fn(fallback, "main").inclusive_cost == _fn(entered, "main").inclusive_cost
    assert _fn(fallback, "main").inclusive_cost == fallback.totals
    assert fallback.lines == entered.lines


def test_cut_dump_is_incomplete_and_still_bounded() -> None:
    text = (FIXTURES / "callgrind_ir.kcg").read_text()
    cut = text[: text.index("fn=(711) is_odd'2")]
    r = reduce_profile(parse_callgrind(cut), SOURCE)
    assert r.complete is False
    assert r.totals.ir == 376426  # from the leading summary: line
    for row in _rows(r):
        assert _within(row.inclusive_cost, r.totals), row


def test_line_zero_counts_toward_user_self_but_is_never_a_row() -> None:
    """Instructions without line info sit on line 0: they are still the user's own cost,
    but no source line can show them."""
    r = _reduce(
        "fl=(1) /w/target.c\nfn=(1) main\n0 10\n3 5\n"
        "cfi=(2) /lib/m.c\ncfn=(2) malloc\ncalls=1 1\n0 20\n"
        "fl=(2)\nfn=(2)\n1 20\n",
        totals="35",
    )
    assert [line.line for line in r.lines] == [3]
    assert r.user_self.ir == 15
    assert _fn(r, "main").self_cost.ir == 15


def test_negative_line_from_a_bad_relative_position_is_never_a_row() -> None:
    r = _reduce("fl=(1) /w/target.c\nfn=(1) main\n2 1\n-5 4\n", totals="5")
    assert [line.line for line in r.lines] == [2]
    assert r.user_self.ir == 5
