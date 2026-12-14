"""What each access of a line depends on: short circuits, ternaries, one-line bodies."""

from __future__ import annotations

import pytest

from tracelab.analysis.evaluation_guards import UNPROVEN, Condition, is_checkable
from tracelab.analysis.memory_access import analyze_line

T, F = True, False


def conditions(line: str, before: str = "") -> dict[str, list[tuple[str, bool]]]:
    found: dict[str, list[tuple[str, bool]]] = {}
    for access in analyze_line(line, before).accesses:
        assert access.expression not in found, "write each access once"
        found[access.expression] = [(c.text, c.holds) for c in access.conditions]
    return found


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("x = a[i] && b[j];", {"a[i]": [], "b[j]": [("a[i]", T)]}),
        ("x = p && q || a[i];", {"a[i]": [("p && q", F)]}),
        ("x = p || q && a[i];", {"a[i]": [("p", F), ("q", T)]}),
        ("x = p && q && a[i];", {"a[i]": [("p && q", T)]}),
        ("x = p && (q || a[i]);", {"a[i]": [("p", T), ("q", F)]}),
        ("x = (p && q) + a[i];", {"a[i]": []}),
        ("f(p && q, a[i]);", {"a[i]": []}),
        ("f(p && a[i], q);", {"a[i]": [("p", T)]}),
        ("x = b[p && a[i]];", {"b[p && a[i]]": [], "a[i]": [("p", T)]}),
        ("x = p && b[a[i]];", {"b[a[i]]": [("p", T)], "a[i]": [("p", T)]}),
        ("int x = (i < 4) ? a[i] : b[i];", {"a[i]": [("(i < 4)", T)], "b[i]": [("(i < 4)", F)]}),
        (
            "x = p ? a[0] : q ? a[1] : a[2];",
            {"a[0]": [("p", T)], "a[1]": [("p", F), ("q", T)], "a[2]": [("p", F), ("q", F)]},
        ),
        (
            "x = p ? q ? a[0] : a[1] : a[2];",
            {"a[0]": [("p", T), ("q", T)], "a[1]": [("p", T), ("q", F)], "a[2]": [("p", F)]},
        ),
        ("x = a[i] ? 1 : 2;", {"a[i]": []}),
        ("return i < 4 && a[i];", {"a[i]": [("i < 4", T)]}),
        ("x = p & a[i];", {"a[i]": []}),
        ("x = i <= n && a[i];", {"a[i]": [("i <= n", T)]}),
        ("a[i] = p && q;", {"a[i]": []}),
        ("x = i < sizeof(b) && a[i];", {"a[i]": [("i < sizeof(b)", T)]}),
    ],
)
def test_short_circuits_and_ternaries(
    line: str, expected: dict[str, list[tuple[str, bool]]]
) -> None:
    assert conditions(line) == expected


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("if (a[j]) b[i] = 0;", {"a[j]": [], "b[i]": [("a[j]", T)]}),
        ("if (i < 4) a[i] = 0; else b[i] = 0;", {"a[i]": [("i < 4", T)], "b[i]": [("i < 4", F)]}),
        (
            "if (p) a[0] = 1; else if (q) a[1] = 1; else a[2] = 1;",
            {"a[0]": [("p", T)], "a[1]": [("p", F), ("q", T)], "a[2]": [("p", F), ("q", F)]},
        ),
        (
            "if (p) { a[0] = 1; a[1] = 1; } a[2] = 1;",
            {"a[0]": [("p", T)], "a[1]": [("p", T)], "a[2]": []},
        ),
        ("if (p) if (q) a[0] = 1; a[1] = 1;", {"a[0]": [("p", T), ("q", T)], "a[1]": []}),
        ("while (p && a[0]) b[0] = 1;", {"a[0]": [("p", T)], "b[0]": [("p && a[0]", T)]}),
        ("for (p = h; q; k++) a[0] = 1;", {"a[0]": [("q", T)]}),
        ("for (p = h;; k++) a[0] = 1;", {"a[0]": []}),
        ("do a[0] = 1; while (a[1]);", {"a[0]": [], "a[1]": []}),
        (
            "if (p) do a[0] = 1; while (a[1]); a[2] = 1;",
            {"a[0]": [("p", T)], "a[1]": [("p", T)], "a[2]": []},
        ),
        # What a branch may skip by leaving is not proven to run.
        ("if (!p) return; a[0] = 1;", {"a[0]": [("", T)]}),
        ("if (!p) die(); a[0] = 1;", {"a[0]": [("", T)]}),
        ("break; case 2: a[0] = 1;", {"a[0]": [("", T)]}),
        ("switch (k) { case 1: a[0] = 1; }", {"a[0]": [("", T)]}),
        # The stop itself proves the only statement of a line runs.
        ("else a[0] = 1;", {"a[0]": []}),
        ("} else a[0] = 1;", {"a[0]": []}),
        ("case 2: a[0] = 1;", {"a[0]": []}),
        ("default: a[0] = 1;", {"a[0]": []}),
        ("a[1] = 0; } else a[0] = 1;", {"a[1]": [], "a[0]": [("", T)]}),
        ("int v[2] = {a[0], a[1]}, w = a[2];", {"a[0]": [], "a[1]": [], "a[2]": []}),
        (
            "static int f(int k) { if (p) return a[0]; return a[1]; }",
            {"a[0]": [("p", T)], "a[1]": [("", T)]},
        ),
    ],
)
def test_statements_sharing_a_line(line: str, expected: dict[str, list[tuple[str, bool]]]) -> None:
    assert conditions(line) == expected


@pytest.mark.parametrize(
    ("before", "line", "expected"),
    [
        ("if (i < 4 ||", "a[i] > 0)", {"a[i]": [("i < 4", F)]}),
        ("int ok = i < 4", "&& a[i] > 0;", {"a[i]": [("i < 4", T)]}),
        ("int z = i < 4\n? b[i]", ": a[i];", {"a[i]": [("i < 4", F)]}),
        ("return i < 4 &&", "a[i];", {"a[i]": [("i < 4", T)]}),
        ("if (i < 4 ||", "j) a[i] = 0;", {"a[i]": [("i < 4 || j", T)]}),
        (
            "for (i = 0; i < n &&",
            "a[i]; i++) b[i] = 1;",
            {"a[i]": [("i < n", T)], "b[i]": [("i < n && a[i]", T)]},
        ),
        ("f(p && q,", "a[i]);", {"a[i]": []}),
        # A header closed on an earlier line: stopping on the body proves it.
        ("if (next(&i))", "a[i] = 0;", {"a[i]": []}),
        ("while (p && q)", "a[i] = 0;", {"a[i]": []}),
        ("if (p)", "a[0] = 1; else a[1] = 1;", {"a[0]": [("p", T)], "a[1]": [("p", F)]}),
        ("else", "a[i] = 0;", {"a[i]": []}),
        ("case 1:", "a[i] = 0;", {"a[i]": []}),
        # The header's own line is out of reach: what follows its end is unproven.
        ("", "a[0]; i++) a[1] = 0;", {"a[0]": [], "a[1]": [("", T)]}),
    ],
)
def test_conditions_written_on_earlier_lines(
    before: str, line: str, expected: dict[str, list[tuple[str, bool]]]
) -> None:
    assert conditions(line, before) == expected


@pytest.mark.parametrize(
    ("text", "checkable"),
    [
        ("i < 4", True),
        ("p != NULL", True),
        ("i < sizeof(a) / sizeof(a[0])", True),
        ("n * k > 3", True),
        ("s.len > 0", True),
        ("p->n", False),
        ("a[i]", False),
        ("*p > 0", False),
        ("*(p + 1)", False),
        ("next()", False),
        ("i++", False),
        ("total > 1", False),  # the line assigns ``total``
    ],
)
def test_only_plain_conditions_are_evaluated(text: str, checkable: bool) -> None:
    assert is_checkable(Condition(text, holds=True), frozenset({"total"})) is checkable


def test_an_unproven_condition_is_never_evaluated() -> None:
    assert not is_checkable(UNPROVEN, frozenset())
