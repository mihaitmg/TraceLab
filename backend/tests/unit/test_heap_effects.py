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
    library_calls,
    may_mutate_heap,
    released_through_address,
    retained_by_library,
    retaining_functions,
    transparent_macros,
)
from tracelab.contracts.protocol import TraceMode


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("(*fp)(p);", True),
        ("ops[i](x);", True),
        ("s->handler(x);", True),
        ("s->free(x);", True),
        ("(s->handler)(x);", True),
        ("(*(s->handler))(x);", True),
        ("(*pick())(x);", True),
        ("pick()(x);", True),
        ("if (n) (x);", False),
        ("while (n) (x)++;", False),
        ("free(p);", False),
        ("f(g(x));", False),
        ("n = (int)(a + b);", False),
        ("q = (char *)(p + 1);", False),
        ("r = (unsigned long)(x);", False),
        ("uintptr_t addr = (uintptr_t)(p);", False),
        ("v = (uint64_t)(p) >> 4;", False),
        ("d = (intptr_t)(p) - (intptr_t)(q);", False),
        ("n = (int32_t)(x);", False),
        ("ok = (bool)(p);", False),
        ("off = (ptrdiff_t)(q - p);", False),
        ("w = (wchar_t)(c);", False),
        ("(handler_t)(x);", True),
        ("q = (char * const)(p);", False),
        ("q = (struct Node *restrict)(p);", False),
        ("q = (void * volatile *)(p);", False),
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
        ("((void **)buf)[0] = blk;", "into", True),
        ("*(p + 1) = blk;", "into", True),
        ("**pp = blk;", "into", True),
        ("x = (p[0] = b) != 0;", "into", True),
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


@pytest.mark.parametrize(
    ("line", "calls"),
    [
        ("ops.free(s);", [("", ("s",))]),
        ("ops -> free (s);", [("", ("s",))]),
        ("a.b->visit(s);", [("", ("s",))]),  # a member, whatever user function shares its name
        ("pick()(s);", [("pick", ()), ("", ("s",))]),
        ("visit(1)(s);", [("", ("s",))]),
        ("pick()()(s);", [("pick", ()), ("", ()), ("", ("s",))]),
        ("(*fp)(s);", [("", ("s",))]),
        ("return (fp)(s);", [("", ("s",))]),
        ("if (x) (*fp)(s);", [("", ("s",))]),
        ("if (x) (s);", []),
        ("while (n) (f)(s);", [("", ("s",))]),
        ("n = sizeof(x) (s);", []),
        ("p = (char *)(s);", []),
        ("return (char *)(s);", []),
        ("free(s);", [("free", ("s",))]),
    ],
)
def test_library_calls_tell_callee_expressions_from_names(
    line: str, calls: list[tuple[str, tuple[str, ...]]]
) -> None:
    assert list(library_calls(line, frozenset({"visit"}))) == calls


@pytest.mark.parametrize("maker", ["(*maker)()", "makers[0]()", "pick()()", "ops->make()"])
def test_a_value_made_through_a_pointer_is_computed(maker: str) -> None:
    retained = _retained(f"putenv({maker});")
    assert ("putenv", maker, True) in retained
    assert ("putenv", maker, False) not in retained


def test_a_shifted_index_is_never_an_expression_to_evaluate() -> None:
    assert _retained("putenv(envs[i >>= 1]);") == [
        ("putenv", "envs", False),
        ("putenv", "i", False),
    ]


def test_compiler_extensions_are_no_calls() -> None:
    line = "static void boot(void) __attribute__((constructor)); typeof(p) q;"
    assert _retained(line, frozenset({"boot"})) == []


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


def test_scalar_arguments_and_scalar_libc_calls_retain_nothing() -> None:
    assert _retained("assert(p != NULL); srand(time(NULL)); d = sqrt(x * x + y * y);") == []
    assert _retained("keep_flag(p == q, !done, sizeof *p, a < b);") == []
    assert _retained("keep_ptr(p->next, a << 2);") == [
        ("keep_ptr", "p->next", False),
        ("keep_ptr", "a << 2", False),
    ]


def test_transparent_macros_expand_to_no_retaining_call() -> None:
    macros = {"MAX": "((a) > (b) ? (a) : (b))", "SET": "putenv(k)", "WRAP": "SET(k)"}
    assert transparent_macros(macros, frozenset()) == {"MAX"}  # WRAP expands to SET
    skipped = transparent_macros(macros, frozenset())
    assert _retained("h = 1 + MAX(height(l), height(r));", skipped | {"height"}) == []
    assert _retained("SET(s);", skipped) == [("SET", "s", False)]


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


def test_released_through_address_lists_pointers_handed_by_address_to_argz_envz() -> None:
    line = "argz_add(&argz, &len, s); envz_strip(&env, &n); getline(&buf, &cap, f);"
    assert released_through_address(line, frozenset()) == ("argz", "len", "env", "n")
    assert released_through_address("argz_count(argz, len);", frozenset()) == ()
