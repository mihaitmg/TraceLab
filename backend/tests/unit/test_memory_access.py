"""Syntactic memory accesses of single C lines (no debugger)."""

from __future__ import annotations

import pytest

from tracelab.analysis.evaluation_guards import Condition, strip_sizeof
from tracelab.analysis.memory_access import analyze_line

Shape = tuple[str, str, str, str, str | None]
"""``(kind, mode, expression, base, target)``."""


def shapes(line: str) -> list[Shape]:
    return [(a.kind, a.mode, a.expression, a.base, a.target) for a in analyze_line(line).accesses]


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("int stale = gone->id;", [("member", "read", "gone->id", "gone", "stale")]),
        ("*slot = v;", [("deref", "write", "*slot", "slot", None)]),
        ("x = *p * 2;", [("deref", "read", "*p", "p", "x")]),
        ("total += scores[k];", [("subscript", "read", "scores[k]", "scores", "total")]),
        ("p->count++;", [("member", "write", "p->count", "p", None)]),
        ("++a[i];", [("subscript", "write", "a[i]", "a", None)]),
        ("(*p).v = 3;", [("deref", "write", "*p", "p", None)]),
        (
            "m[i][j] += 1;",
            [
                ("subscript", "read", "m[i]", "m", None),
                ("subscript", "write", "m[i][j]", "m[i]", None),
            ],
        ),
        (
            "return t->left->height;",
            [
                ("member", "read", "t->left", "t", None),
                ("member", "read", "t->left->height", "t->left", None),
            ],
        ),
        (
            "node->left = insert(node->left, key);",
            [
                ("member", "write", "node->left", "node", None),
                ("member", "read", "node->left", "node", None),
            ],
        ),
        (
            "y = arr[idx[k]];",
            [
                ("subscript", "read", "arr[idx[k]]", "arr", "y"),
                ("subscript", "read", "idx[k]", "idx", None),
            ],
        ),
        (
            "Node *next = cur->next, *after = next->next;",
            [
                ("member", "read", "cur->next", "cur", "next"),
                ("member", "read", "next->next", "next", "after"),
            ],
        ),
        (
            "grid.cells[r][c] = 0;",
            [
                ("subscript", "read", "grid.cells[r]", "grid.cells", None),
                ("subscript", "write", "grid.cells[r][c]", "grid.cells[r]", None),
            ],
        ),
    ],
)
def test_accesses_reads_writes_and_targets(line: str, expected: list[Shape]) -> None:
    assert shapes(line) == expected


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (
            "if (dist[u] + w < dist[v]) dist[v] = dist[u] + w;",
            [
                ("subscript", "read", "dist[u]", "dist", None),
                ("subscript", "read", "dist[v]", "dist", None),
                ("subscript", "write", "dist[v]", "dist", None),
            ],
        ),
        (
            "while (p != NULL && p->key != k) p = p->next;",
            [
                ("member", "read", "p->key", "p", None),
                ("member", "read", "p->next", "p", "p"),
            ],
        ),
        (
            "for (int k = 0; k <= n; k++) total += scores[k];",
            [("subscript", "read", "scores[k]", "scores", "total")],
        ),
    ],
)
def test_control_headers_are_read_and_their_bodies_analyzed(
    line: str, expected: list[Shape]
) -> None:
    assert shapes(line) == expected


@pytest.mark.parametrize(
    "line",
    [
        "q = &arr[i];",  # an address, not a load
        "r = &p->next;",
        "n = sizeof(p->x) + sizeof *q;",  # sizeof operands are never evaluated
        "x = a & b;",
        "free(gone);",
        "int *buf = (int *) malloc(n * sizeof(int));",
        "y = f(x)->next;",  # a call's result cannot be followed syntactically
        "total = 0;",
    ],
)
def test_lines_without_accesses(line: str) -> None:
    assert shapes(line) == []


@pytest.mark.parametrize(
    ("line", "assigned"),
    [
        ("int stale = gone->id;", {"stale"}),
        ("int left = 0, right = n - 1;", {"left", "right"}),
        ("total += scores[k];", {"total"}),
        ("a = b = c;", {"a", "b"}),
        ("x++;", {"x"}),
        ('scanf("%d", &n);', {"n"}),
        ("p->next = q;", set()),
        ("a[i] = 1;", set()),
        ("if (x == y) z = 1;", {"z"}),
        ("for (int k = 0; k < n; k++)", {"k"}),
    ],
)
def test_assigned_plain_variables(line: str, assigned: set[str]) -> None:
    assert analyze_line(line).assigned == frozenset(assigned)


def test_the_assignment_target_is_never_misread_as_a_declaration() -> None:
    # Regression: ``dist[v] = …`` once parsed as declaring ``ist`` of type ``d``.
    effects = analyze_line("dist[v] = dist[u] + w;")
    assert ("subscript", "write", "dist[v]", "dist", None) in shapes("dist[v] = dist[u] + w;")
    assert effects.assigned == frozenset()


def test_sizeof_operands_are_blanked() -> None:
    assert "p" not in strip_sizeof("n = sizeof *p;")
    assert "x" not in strip_sizeof("n = sizeof(s->x[2]) + 1;")
    assert strip_sizeof("no size here") == "no size here"


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("return n * p[i];", [("subscript", "read", "p[i]", "p", None)]),
        ("case 1: return n * p[i];", [("subscript", "read", "p[i]", "p", None)]),
        ("else return n * p[0];", [("subscript", "read", "p[0]", "p", None)]),
        ("if (n * *p)", [("deref", "read", "*p", "p", None)]),
        ("while (n * p[i]) i--;", [("subscript", "read", "p[i]", "p", None)]),
        ("switch (n * p[0]) {", [("subscript", "read", "p[0]", "p", None)]),
        (
            "for (; n * *p; n * *q)",
            [("deref", "read", "*p", "p", None), ("deref", "read", "*q", "q", None)],
        ),
    ],
)
def test_a_product_where_no_declaration_may_stand_is_an_expression(
    line: str, expected: list[Shape]
) -> None:
    """``n * p[i];`` alone declares ``p``; after ``return`` or in a condition it cannot."""
    assert shapes(line) == expected


@pytest.mark.parametrize(
    ("line", "assigned"),
    [("foo_t * p = q->z;", {"p"}), ("for (node_t *p = head; p; p = p->next)", {"p"})],
)
def test_declarations_still_assign_their_names(line: str, assigned: set[str]) -> None:
    assert analyze_line(line).assigned == assigned


@pytest.mark.parametrize(
    ("line", "assigned", "expected"),
    [
        ("int (*ft[2])(int) = {up, up};", {"ft"}, []),
        ("int (*pa[3])[4] = {&q, &q, &q};", {"pa", "q"}, []),
        ("int (*ft[2])(int);", set(), []),
        ("struct Node *(*make)(int) = table[1];", {"make"}, ["table[1]"]),
        ("static unsigned (* const volatile fp)(void) = s->run;", {"fp"}, ["s->run"]),
        ("Row (*rows)[4] = grid[i];", {"rows"}, ["grid[i]"]),
        ("int(*rows)[4] = grid[i];", {"rows"}, ["grid[i]"]),
        ("int (*(*deep)[3])(int) = &ft;", {"deep", "ft"}, []),
        ("int n = v[0], (*pa[3])[4] = {&q};", {"n", "pa", "q"}, ["v[0]"]),
        ("for (int (*r)[4] = m; r < end; r++)", {"r"}, []),
    ],
)
def test_declarators_in_parentheses_declare_and_access_nothing(
    line: str, assigned: set[str], expected: list[str]
) -> None:
    effects = analyze_line(line)
    assert effects.assigned == assigned
    assert [a.expression for a in effects.accesses] == expected


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("(*ft[0])(1);", ["ft[0]", "*ft[0]"]),
        ("int y = (*ft[i])(3);", ["ft[i]", "*ft[i]"]),
        ("return ft[0](0);", ["ft[0]"]),
        ("return (*pa[0])[1];", ["pa[0]", "*pa[0]"]),
        ("x = n * (*pa[2])[1];", ["pa[2]", "*pa[2]"]),
        ("get(*i)[3] = 1;", ["*i"]),
        ("foo (*p->f)(3);", ["p->f", "*p->f"]),
        ("use (*p);", ["*p"]),
    ],
)
def test_calls_and_products_are_no_parenthesised_declarators(
    line: str, expected: list[str]
) -> None:
    assert [a.expression for a in analyze_line(line).accesses] == expected


# --------------------------------------------------------------------------- same-line rebinding
@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("p = malloc(sizeof *p); p->id = 1;", {"p->id": True}),
        ("p = big; p[5] = 1;", {"p[5]": True}),
        ("int *r = make(); r[2] = 0;", {"r[2]": True}),
        ("q->buf = malloc(n); q->buf[3] = 0;", {"q->buf": False, "q->buf[3]": True}),
        ("q = other; q->buf[3] = 0;", {"q->buf": True, "q->buf[3]": True}),
        ("p = p->next;", {"p->next": False}),
        ("x = p->id; p = q;", {"p->id": False}),
        ("p->id = 1; p = q;", {"p->id": False}),
        ("for (p = h; p->id; p = p->next)", {"p->id": False, "p->next": False}),
    ],
)
def test_an_access_through_a_pointer_an_earlier_statement_rebinds_is_marked(
    line: str, expected: dict[str, bool]
) -> None:
    """Before the line runs, such a pointer still holds its old value: not the one used."""
    assert {a.expression: a.rebound for a in analyze_line(line).accesses} == expected


# --------------------------------------------------------------------------- ternary middles
def test_an_assignment_in_the_middle_of_a_ternary_keeps_its_guard() -> None:
    effects = analyze_line("ok ? x = a[99] : 0;")
    assert shapes("ok ? x = a[99] : 0;") == [("subscript", "read", "a[99]", "a", "x")]
    (access,) = effects.accesses
    assert Condition("ok", holds=True) in access.conditions
    assert effects.assigned == {"x"}


def test_a_store_in_the_middle_of_a_ternary_is_a_guarded_write() -> None:
    (access,) = analyze_line("ok ? gone->id = 1 : 0;").accesses
    assert (access.expression, access.mode) == ("gone->id", "write")
    assert Condition("ok", holds=True) in access.conditions


def test_the_value_of_a_ternary_middle_assignment_reaches_the_outer_target() -> None:
    effects = analyze_line("y = ok ? x = gone->id : 0;")
    assert {(a.expression, a.target) for a in effects.accesses} == {
        ("gone->id", "y"),
        ("gone->id", "x"),
    }
    assert all(Condition("ok", holds=True) in a.conditions for a in effects.accesses)
    assert effects.assigned == {"x", "y"}


# --------------------------------------------------------------------------- chained stores
@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("a = *p = 5;", [("deref", "write", "*p", "p", None)]),
        ("int a = *p = 5;", [("deref", "write", "*p", "p", None)]),
        ("p->v = q->w = 0;", [("member", "write", "p->v", "p", None),
                              ("member", "write", "q->w", "q", None)]),
        ("a = b = c[i];", [("subscript", "read", "c[i]", "c", "a"),
                           ("subscript", "read", "c[i]", "c", "b")]),
    ],
)  # fmt: skip
def test_a_chained_store_is_written_once_and_never_read_back(
    line: str, expected: list[Shape]
) -> None:
    """The value of ``*p = 5`` is the value stored: GCC does not load ``*p`` again."""
    assert shapes(line) == expected


# --------------------------------------------------------------------------- comma operators
@pytest.mark.parametrize(
    ("line", "expected", "assigned"),
    [
        ("a = 1, b = c[9];", [("subscript", "read", "c[9]", "c", "b")], {"a", "b"}),
        ("x = a[9], y = b[9];", [("subscript", "read", "a[9]", "a", "x"),
                                 ("subscript", "read", "b[9]", "b", "y")], {"x", "y"}),
        ("t = (a, b[9]);", [("subscript", "read", "b[9]", "b", "t")], {"t"}),
        ("f(a[1], b[2]);", [("subscript", "read", "a[1]", "a", None),
                            ("subscript", "read", "b[2]", "b", None)], set()),
    ],
)  # fmt: skip
def test_each_comma_operand_is_its_own_assignment(
    line: str, expected: list[Shape], assigned: set[str]
) -> None:
    """``a = 1, b = c[9]`` is ``(a = 1), (b = c[9])``: ``c[9]`` reaches ``b``, never ``a``."""
    assert shapes(line) == expected
    assert analyze_line(line).assigned == assigned


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("p = malloc(sizeof *p), p->id = 1;", {"p->id": True}),
        ("p->id = 1, p = q;", {"p->id": False}),
        ("ok ? p = q, p->id : 0;", {"p->id": True}),
    ],
)
def test_a_comma_operand_rebinds_the_pointers_of_the_next(
    line: str, expected: dict[str, bool]
) -> None:
    """The comma is a sequence point: its left operand has run before the right one."""
    assert {a.expression: a.rebound for a in analyze_line(line).accesses} == expected


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("s.p = q; s.p->id = 1;", {"s.p->id": True}),
        ("s.p++; s.p->id = 1;", {"s.p->id": True}),
        ("init(&q->buf); q->buf[3] = 0;", {"q->buf": False, "q->buf[3]": True}),
        ("int *p = malloc(n), v = p[5];", {"p[5]": True}),
        ("int v = p[5], *p = q;", {"p[5]": False}),
    ],
)
def test_written_member_paths_and_earlier_declarators_rebind(
    line: str, expected: dict[str, bool]
) -> None:
    assert {a.expression: a.rebound for a in analyze_line(line).accesses} == expected
