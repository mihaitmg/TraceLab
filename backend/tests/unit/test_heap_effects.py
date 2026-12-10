from __future__ import annotations

import pytest

from tracelab.analysis.heap_effects import (
    NEVER_RELEASES,
    READ_ONLY_LIBC,
    THREAD_SPAWNING_CALLS,
    HandedValue,
    calls_through_expression,
    count_calls,
    declares_thread_locals,
    enclosing_callee,
    handed_to_library_calls,
    may_mutate_heap,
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


def test_handed_to_library_calls_skips_user_calls_members_and_binary_and() -> None:
    line = "tdestroy(root, release); use(&line, s->next, a && b, m & k);"
    assert handed_to_library_calls(line, frozenset({"use", "release"})) == [
        HandedValue("tdestroy", "root", address_of=False),
        HandedValue("tdestroy", "release", address_of=False),
    ]
    assert handed_to_library_calls("getline(&line, &cap, f);", frozenset()) == [
        HandedValue("getline", "line", address_of=True),
        HandedValue("getline", "cap", address_of=True),
        HandedValue("getline", "f", address_of=False),
    ]
    assert handed_to_library_calls("n = a & b;", frozenset()) == []


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("static _Thread_local int *slot;", True),
        ("__thread char *buf;", True),
        ("thread_local char *buf;", True),
        ("int my__thread_count;", False),
        ("char *threadlocal;", False),
    ],
)
def test_declares_thread_locals(source: str, expected: bool) -> None:
    assert declares_thread_locals(source) is expected


def test_thread_and_release_lists_are_consistent() -> None:
    assert THREAD_SPAWNING_CALLS.isdisjoint(NEVER_RELEASES)
    assert READ_ONLY_LIBC <= NEVER_RELEASES
