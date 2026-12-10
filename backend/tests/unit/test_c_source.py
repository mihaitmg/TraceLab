from tracelab.analysis.c_lexicon import (
    extract_ordered_identifiers,
    is_side_effect_free,
    is_system_or_runtime_symbol,
    strip_comments_and_literals,
)
from tracelab.analysis.c_source import CSourceIndex

SOURCE = """\
#include <stdio.h>
#include <stdlib.h>
#define MAX(a, b) ((a) > (b) ? (a) : (b))

/* A block comment
   spanning lines { with braces } */
typedef struct Node {
    int key;
    struct Node *next;
} Node;

static int helper(int x) { return x * 2; }

int
sum_list(Node *head,
         int bias)
{
    int total = bias; // trailing { comment
    while (head) {
        total += head->key;
        head = head->next;
    }
    printf("done: {%d}\\n", total);
    return total;
}

int main(void) {
    Node *n = malloc(sizeof(Node));
    n->key = helper(3);
    n->next = NULL;
    int s = sum_list(n, 1);
    free(n);
    return MAX(s, 0);
}
"""


def test_strip_preserves_line_numbers() -> None:
    cleaned = strip_comments_and_literals(SOURCE)
    assert cleaned.count("\n") == SOURCE.count("\n")
    assert "with braces" not in cleaned
    assert "done:" not in cleaned
    assert "trailing" not in cleaned


def test_function_spans_and_params() -> None:
    idx = CSourceIndex(SOURCE)
    assert set(idx.functions) == {"helper", "sum_list", "main"}
    helper = idx.functions["helper"]
    assert (helper.header_line, helper.end_line) == (12, 12)
    assert helper.params == ("x",)
    sum_list = idx.functions["sum_list"]
    assert sum_list.header_line == 15
    assert sum_list.end_line == 25
    assert sum_list.params == ("head", "bias")
    main = idx.functions["main"]
    assert (main.header_line, main.end_line) == (27, 34)
    assert main.params == ()
    assert idx.function_at_line(20) is sum_list
    assert idx.function_body("main").startswith("{")
    assert idx.function_body("main").rstrip().endswith("}")
    assert idx.function_body("nope") == ""
    assert idx.function_span("nope", anchor_line=29) is main


def test_free_sites_and_user_call_lines() -> None:
    idx = CSourceIndex(SOURCE)
    assert idx.free_exprs(32) == ("n",)
    assert idx.free_exprs(31) == ()
    assert idx.has_user_call(29)  # helper(3)
    assert idx.has_user_call(31)  # sum_list(n, 1)
    assert not idx.has_user_call(28)  # malloc + sizeof only
    assert not idx.has_user_call(23)  # printf only
    assert not idx.has_user_call(19)  # while (...)


def test_identifiers_and_symbol_validity() -> None:
    idx = CSourceIndex(SOURCE)
    assert {"Node", "key", "next", "total", "MAX"} <= idx.identifiers
    assert "int" not in idx.identifiers
    assert "done" not in idx.identifiers
    assert idx.is_valid_user_symbol("total")
    assert idx.is_valid_user_symbol("sum_list#1:head")
    assert not idx.is_valid_user_symbol("__libc_argv")
    assert not idx.is_valid_user_symbol("unknown_var")


def test_lexicon_helpers() -> None:
    assert extract_ordered_identifiers("i - 1 + f(j) + k * i") == ["i", "j", "k"]
    assert is_side_effect_free("i - 1")
    assert is_side_effect_free("(i + 1) * 2")
    assert is_side_effect_free("a == b")
    assert not is_side_effect_free("i++")
    assert not is_side_effect_free("i = 3")
    assert not is_side_effect_free("next_index(i)")
    assert is_system_or_runtime_symbol("_private")
    assert is_system_or_runtime_symbol("buf", "struct __pthread_unwind_buf_t")
    assert is_system_or_runtime_symbol("x@entry")
    assert not is_system_or_runtime_symbol("graph", "struct Graph *")


def test_may_repeat_user_call_counts_call_sites_and_loops_not_the_own_header() -> None:
    idx = CSourceIndex(
        "int f(int n) { return n ? f(n - 1) : 0; }\n"
        "int g(void) { return f(1) + f(2); }\n"
        "void h(int n) { for (int i = 0; i < n; i++) f(i); }\n"
        "int k(void) { return f(1) + abs(2); }\n"
    )
    assert not idx.may_repeat_user_call(1)
    assert idx.may_repeat_user_call(2)
    assert idx.may_repeat_user_call(3)
    assert not idx.may_repeat_user_call(4)
