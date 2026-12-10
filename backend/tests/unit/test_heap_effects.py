from __future__ import annotations

import pytest

from tracelab.analysis.heap_effects import (
    NEVER_RELEASES,
    READ_ONLY_LIBC,
    RELEASING_CALLS,
    HandedValue,
    calls_through_expression,
    count_calls,
    enclosing_callee,
    handed_to_untraced_calls,
    may_mutate_heap,
    releasing_functions,
    repeats_heap_calls,
)
from tracelab.contracts.protocol import TraceMode


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("(*fp)(p);", True),
        ("ops[i](x);", True),
        ("s->handler(x);", True),
        ("free(p);", False),
        ("f(g(x));", False),
        ("n = (int)(a + b);", False),
        ("q = (char *)(p + 1);", False),
        ("r = (unsigned long)(x);", False),
    ],
)
def test_calls_through_expression(line: str, expected: bool) -> None:
    assert calls_through_expression(line) is expected


def test_count_calls_matches_whole_names() -> None:
    assert count_calls("free(a); free (b); my_free(c);", "free") == 2


USER_FUNCTIONS = frozenset({"visit", "main"})


@pytest.mark.parametrize(
    ("line", "mode", "expected"),
    [
        ("p->next = q;", "into", True),
        ("a[i] = 1;", "into", True),
        ("*slot = v;", "into", True),
        ("p->count++;", "into", True),
        ("i++;", "into", False),
        ("p = p->next;", "into", False),
        ("x = *p + a[i];", "into", False),
        ("n = strlen(s);", "into", False),
        ("printf(    , p->data);", "into", False),
        ("if (n > 0 && sizeof(x) > 2)", "into", False),
        ("strcpy(t, s);", "into", True),
        ("visit(p);", "into", False),
        ("visit(p);", "over", True),
        ("helper(p);", "into", True),  # not a user function: may land anywhere
        ("(*fp)(p);", "into", True),
        ("free(p);", "into", True),
        ("q = malloc(4);", "into", True),
        ("return make(n);", "into", True),
    ],
)
def test_may_mutate_heap(line: str, mode: TraceMode, expected: bool) -> None:
    assert may_mutate_heap(line, USER_FUNCTIONS, mode) is expected


def test_read_only_libc_lists_no_allocator_or_writer() -> None:
    assert {"printf", "strlen", "memcmp", "abs"} <= READ_ONLY_LIBC
    assert not {"malloc", "calloc", "realloc", "free", "strcpy", "memset"} & READ_ONLY_LIBC


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("for (i = 0; i < n; i++) free(rows[i]);", True),
        ("for (i = 0; i < n; i++) rows[i] = malloc(16);", True),
        ("while (p) { free(p); p = q; }", True),
        ("do { q = realloc(q, n); } while (!q);", True),
        ("for (i = 0; i < n; i++) {", False),
        ("free(rows[i]);", False),
        ("for (i = 0; i < n; i++) total += rows[i][0];", False),
    ],
)
def test_repeats_heap_calls(line: str, expected: bool) -> None:
    assert repeats_heap_calls(line) is expected


@pytest.mark.parametrize(
    ("line", "marker", "expected"),
    [
        ("getline(&line, &cap, f);", "&cap", "getline"),
        ("x = f(g(a), b);", "b", "f"),
        ("x = f(g(a), b);", "a", "g"),
        ("x = a + b;", "b", None),
        ("if (check(&p)) n++;", "&p", "check"),
        ("x = f((char *)&p);", "&p", "f"),
        ("(*fp)(a);", "a", ""),
        ("ops[i](a);", "a", ""),
    ],
)
def test_enclosing_callee(line: str, marker: str, expected: str | None) -> None:
    assert enclosing_callee(line, line.index(marker)) == expected


def test_handed_to_untraced_calls_skips_user_calls_members_and_binary_and() -> None:
    line = "tdestroy(root, release); use(&line, s->next, a && b, m & k);"
    assert handed_to_untraced_calls(line, frozenset({"use", "release"})) == [
        HandedValue("tdestroy", "root", address_of=False),
        HandedValue("tdestroy", "release", address_of=False),
    ]
    assert handed_to_untraced_calls("getline(&line, &cap, f);", frozenset()) == [
        HandedValue("getline", "line", address_of=True),
        HandedValue("getline", "cap", address_of=True),
        HandedValue("getline", "f", address_of=False),
    ]
    assert handed_to_untraced_calls("n = a & b;", frozenset()) == []


def test_releasing_functions_follow_calls_transitively() -> None:
    bodies = {
        "cmp": "{ return *(int *)a - *(int *)b; }",
        "show": '{ printf("%d", x); }',
        "drop": "{ free(p); }",
        "wrap": "{ drop(p); }",
        "outer": "{ wrap(p); show(1); }",
        "close_it": "{ fclose(f); }",
        "dispatch": "{ (*fn)(p); }",
        "hand": "{ tdestroy(r, free); }",
    }
    assert releasing_functions(bodies) == {"drop", "wrap", "outer", "close_it", "dispatch", "hand"}


def test_release_lists_are_consistent() -> None:
    assert RELEASING_CALLS.isdisjoint(NEVER_RELEASES)
    assert READ_ONLY_LIBC <= NEVER_RELEASES
