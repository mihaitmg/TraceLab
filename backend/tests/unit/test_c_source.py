import pytest

from tracelab.analysis.c_lexicon import (
    extract_ordered_identifiers,
    is_side_effect_free,
    is_system_or_runtime_symbol,
    strip_comments_and_literals,
)
from tracelab.analysis.c_source import CSourceIndex, source_lines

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


@pytest.mark.parametrize(
    "expr",
    ["(*fn)()", "(* fn)(1)", "(*o->cb)(x)", "fns[i](x)", "i <<= 1", "i >>= 1", "i += 1", "next(i)"],
)
def test_calls_and_assignments_have_side_effects(expr: str) -> None:
    assert not is_side_effect_free(expr)


@pytest.mark.parametrize(
    "expr",
    ["(int)(i)", "(Len)(i)", "((char *)p)[1]", "i << 1", "i <= n", "i >= n", "n / sizeof(int)"],
)
def test_casts_shifts_and_comparisons_have_none(expr: str) -> None:
    assert is_side_effect_free(expr)


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("(*hook)(n);", True),
        ("fns[i](n);", True),
        ("(*ops->cb)(n);", True),
        ("(ops->cb)(n);", True),
        ("ops->free(n);", True),  # a member named like a libc function
        ("free(n);", False),
        ("n = (int)(x);", False),
        ("if (n) (x)++;", False),
    ],
)
def test_a_call_through_a_pointer_may_be_a_user_call(line: str, expected: bool) -> None:
    assert CSourceIndex(line).has_user_call(1) is expected


@pytest.mark.parametrize(
    "header",
    [
        "static int (*pick(char *from, int n))(int)",
        "int (*(*pick(char *from, int n))(int))(char)",
        "int (*pick(char *from, int n))[4]",
        "int (*\npick(char *from, int n))(int)",
    ],
)
def test_functions_returning_pointers_to_functions_or_rows_are_indexed(header: str) -> None:
    index = CSourceIndex(f"{header} {{\n    return 0;\n}}\nint main(void) {{\n    return 0;\n}}\n")
    assert set(index.functions) == {"pick", "main"}
    span = index.functions["pick"]
    assert span.params == ("from", "n")
    assert index.clean_line(span.end_line) == "}"
    assert index.clean_line(span.header_line).count("pick") == 1


def test_an_initialised_function_pointer_table_is_no_function() -> None:
    assert not CSourceIndex("int (*table[2])(int) = { up, down };\n").functions


def test_the_part_of_a_statement_on_earlier_lines() -> None:
    index = CSourceIndex("n = 1;\nif (n < 4 && // why\n\n    n > 2 &&\n    m)\n    n = 2;\n")
    assert index.statement_before(2) == ""
    assert index.statement_before(5) == "if (n < 4 &&\nn > 2 &&"
    assert index.statement_before(6) == "if (n < 4 &&\nn > 2 &&\nm)"
    assert index.statement_before(0) == index.statement_before(99) == ""


@pytest.mark.parametrize(
    ("body", "lines"),
    [
        (" {\n    f();\n    g();\n}\nh();", range(2, 5)),
        ("\n    f();\nh();", range(2, 3)),
        ("\n    if (a)\n        f();\n    else {\n        g();\n    }\nh();", range(2, 7)),
        (" f();\nh();", range(2, 2)),
    ],
)
def test_the_lines_below_a_for_that_belong_to_its_body(body: str, lines: range) -> None:
    index = CSourceIndex(f"for (i = 0; i < n; i++){body}\n")
    assert index.loop_body_lines(1) == lines
    assert index.loop_body_lines(lines.stop) == range(0)  # no loop starts there


def test_names_declared_at_file_scope() -> None:
    index = CSourceIndex(
        "static int count, *list;\nint (*order)(int);\nstruct S { int field; } one;\n"
        "int main(void) {\n    int local = 0;\n    return local;\n}\n"
    )
    assert {"count", "list", "order", "one"} <= index.file_scope_names
    assert not {"local", "field", "main", "int"} & index.file_scope_names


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


CONTINUED = """\
#define SQUARE(a) \\
    ((a) * \\
     (a))
#define KEEP(p) \\
    putenv(p)
static const char *text(void) {
    return "open { \\
 close";
}
int main(void) {
    return SQUARE(2);
}
"""


@pytest.mark.parametrize("ending", ["\r\n", "\r"])
def test_line_endings_do_not_change_the_index(ending: str) -> None:
    """A continued literal or directive ends with ``\\`` and the line break, whatever it is."""
    unix, other = CSourceIndex(CONTINUED), CSourceIndex(CONTINUED.replace("\n", ending))
    assert set(unix.functions) == {"text", "main"}
    assert other.functions == unix.functions
    assert other.function_macros == unix.function_macros
    assert other.code_text == unix.code_text
    assert other.raw_lines == unix.raw_lines


@pytest.mark.parametrize("char", ["\f", "\v", "\x1c", "\x85", "\u2028"])
def test_only_line_breaks_number_lines(char: str) -> None:
    """gcc counts ``\\n``, ``\\r\\n`` and ``\\r``; a form feed is plain white space."""
    idx = CSourceIndex(f"int g;\n{char}\nint main(void) {{\n    return g;\n}}\n")
    assert idx.line_count == 5
    assert idx.clean_line(4) == "return g;"
    assert idx.functions["main"].header_line == 3


SPREAD = """\
int main(void) {
    buf[0]

#define NOISE 1
        = blk;  // both halves are one statement
    int n = 1;
    if (n)
        n = total(1,
                  2);
}
"""


def test_enclosing_statement_joins_the_lines_around_a_break() -> None:
    idx = CSourceIndex(SPREAD)
    assert idx.enclosing_statement(2) == idx.enclosing_statement(5) == "buf[0]\n= blk;"
    assert idx.enclosing_statement(6) == "int n = 1;"
    assert idx.enclosing_statement(8) == "if (n)\nn = total(1,\n2);"
    assert idx.enclosing_statement(1) == "int main(void) {"
    assert idx.enclosing_statement(0) == idx.enclosing_statement(99) == ""


def test_source_lines_ends_the_last_line_with_the_final_newline() -> None:
    assert source_lines("a\nb\n") == ["a", "b"]
    assert source_lines("a\r\nb\rc") == ["a", "b", "c"]
    assert source_lines("a\n\n") == ["a", ""]
    assert source_lines("") == []


def test_standard_typedef_names_are_never_identifiers() -> None:
    """``uintptr_t`` and ``ptrdiff_t`` are type names, like ``size_t``: no program symbol."""
    idx = CSourceIndex("int main(void) { uintptr_t a = 0; ptrdiff_t d = 0; size_t n = 0; }")
    assert {"a", "d", "n"} <= idx.identifiers
    assert not {"uintptr_t", "ptrdiff_t", "intptr_t", "size_t"} & idx.identifiers
