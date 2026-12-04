import pytest

from tracelab.analysis.declarations import (
    Declarator,
    parse_declaration,
    parse_parameter_names,
    split_c_declarators,
)


def test_split_declarators_respects_nesting_and_quotes() -> None:
    assert split_c_declarators("a = 0, b = arr[i, j], c = {1, 2}") == [
        "a = 0",
        "b = arr[i, j]",
        "c = {1, 2}",
    ]
    assert split_c_declarators("x = f(1, 2), y = ','") == ["x = f(1, 2)", "y = ','"]


@pytest.mark.parametrize(
    ("stmt", "expected"),
    [
        ("int left = 0, right = n - 1;", [("left", True), ("right", True)]),
        ("int a, b = 2, *c;", [("a", False), ("b", True), ("c", False)]),
        ("AVLNode *T2 = x->right;", [("T2", True)]),
        ("struct Node **table = NULL", [("table", True)]),
        ("int arr[10];", [("arr", False)]),
        ("int dp[5][6] = {{0}}", [("dp", True)]),
        ("unsigned long long total = 0", [("total", True)]),
        ('const char *s = "a,b"', [("s", True)]),
        ("Node n", [("n", False)]),
        ("int ok = a == b", [("ok", True)]),
        ("int i = 0", [("i", True)]),
    ],
)
def test_parse_declaration(stmt: str, expected: list[tuple[str, bool]]) -> None:
    assert parse_declaration(stmt) == [Declarator(n, init) for n, init in expected]


@pytest.mark.parametrize(
    "stmt",
    [
        "return x",
        "x = 5",
        "x += 1",
        "if (a) b = 1",
        "while (x)",
        "free(p)",
        'printf("%d", x)',
        "a[i] = b",
        "dist[v] = dist[u] + w",
        "total = 0",
        "p->next = q",
        "i++",
        "goto end",
        "else x = 1",
        "",
    ],
)
def test_non_declarations_are_rejected(stmt: str) -> None:
    assert parse_declaration(stmt) == []


def test_parameter_names() -> None:
    assert parse_parameter_names("int *a, int n") == ["a", "n"]
    assert parse_parameter_names("struct Node **head, int matrix[][4]") == ["head", "matrix"]
    assert parse_parameter_names("void") == []
    assert parse_parameter_names("") == []
    assert parse_parameter_names("int (*cmp)(const void *, const void *), int n") == ["cmp", "n"]
    assert parse_parameter_names("int, char") == []
