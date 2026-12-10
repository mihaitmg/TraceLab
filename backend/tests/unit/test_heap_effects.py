from __future__ import annotations

import pytest

from tracelab.analysis.heap_effects import (
    NEVER_RELEASES,
    NEVER_RETAINS,
    READ_ONLY_LIBC,
    THREAD_SPAWNING_CALLS,
    calls_through_expression,
    count_calls,
    declares_thread_locals,
    may_mutate_heap,
    retained_by_library,
    retaining_functions,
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


def _retained(line: str, users: frozenset[str] = frozenset()) -> list[tuple[str, str, bool]]:
    return [(r.callee, r.expression, r.computed) for r in retained_by_library(line, users)]


def test_retained_by_library_lists_putenv_setvbuf_tsearch_args_not_printf() -> None:
    assert _retained("putenv(s);") == [("putenv", "s", False)]
    assert _retained("setvbuf(stdout, cfg->buf, _IOFBF, BUFSIZ);") == [
        ("setvbuf", "stdout", False),
        ("setvbuf", "cfg->buf", False),
        ("setvbuf", "_IOFBF", False),
        ("setvbuf", "BUFSIZ", False),
    ]
    assert _retained("tsearch(strdup(keys[i]), &root, compare);", frozenset({"compare"})) == [
        ("tsearch", "strdup(keys[i])", True),
        ("tsearch", "keys", False),
        ("tsearch", "i", False),
        ("tsearch", "&root", False),
        ("tsearch", "compare", False),
    ]
    assert _retained('printf("%s", s); free(s); q = strdup(s); memcpy(d, s, n);') == []
    assert _retained("n = strlen(s) + sizeof(int);") == []


def test_retained_by_library_skips_user_calls_casts_and_literals() -> None:
    assert _retained("keep(p); x = (int)(y);", frozenset({"keep"})) == []
    assert _retained('putenv((char *)p); setenv("K", "", 0);') == [("putenv", "(char *)p", False)]
    assert _retained("(*fp)(node, 3);") == [("", "node", False)]


def test_retained_by_library_reads_calls_split_over_lines() -> None:
    assert _retained("setvbuf(stdout,") == []
    assert _retained("setvbuf(stdout,\nbuf, _IOFBF, n);") == [
        ("setvbuf", "stdout", False),
        ("setvbuf", "buf", False),
        ("setvbuf", "_IOFBF", False),
        ("setvbuf", "n", False),
    ]


def test_side_effecting_arguments_list_the_names_they_read() -> None:
    assert _retained("putenv(p++); setbuf(f, q = s->buf);") == [
        ("putenv", "p", False),
        ("setbuf", "f", False),
        ("setbuf", "q", False),
        ("setbuf", "s->buf", False),
    ]


def test_retaining_functions_follow_user_calls() -> None:
    bodies = {
        "export": "{ char *c = strdup(s); putenv(c); }",
        "wrap": "{ export(s); }",
        "show": '{ printf("%s", s); free(s); }',
        "indirect": "{ (*fn)(p); }",
    }
    assert retaining_functions(bodies) == {"export", "wrap", "indirect"}
    del bodies["export"], bodies["wrap"]
    assert retaining_functions(bodies) == set()  # nothing a function pointer could reach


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


def test_thread_release_and_retention_lists_are_consistent() -> None:
    assert THREAD_SPAWNING_CALLS.isdisjoint(NEVER_RETAINS)
    assert READ_ONLY_LIBC <= NEVER_RELEASES <= NEVER_RETAINS
    assert {"free", "realloc", "strdup", "getline", "qsort"} <= NEVER_RETAINS
    assert not {"putenv", "setvbuf", "setbuf", "tsearch", "argz_add", "envz_add"} & NEVER_RETAINS
