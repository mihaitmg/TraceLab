from __future__ import annotations

import pytest

from tracelab.analysis.heap_effects import (
    READ_ONLY_LIBC,
    calls_through_expression,
    count_calls,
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
