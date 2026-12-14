from collections.abc import Mapping

import pytest

from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.scope_filter import ScopeFilter

# Line numbers are referenced by the tests below; keep the layout stable.
SOURCE = """\
int binary_search(int *a, int n, int target) {
    int left = 0, right = n - 1;
    int mid;
    while (left <= right) {
        mid = left + (right - left) / 2;
        if (a[mid] == target) {
            int found = mid;
            return found;
        }
        if (a[mid] < target) left = mid + 1; else right = mid - 1;
    }
    return -1;
}

int main(void) {
    int arr[6] = {1, 3, 5, 7, 9, 11};
    int scratch[4];
    int total = 0;
    for (int i = 0; i < 6; i++) {
        total += arr[i];
    }
    for (int k = 0; k < 2; k++) total += k;
    int x; int y = 2;
    struct { int a; int b; } pair = {1, 2};
    int r = binary_search(arr, 6, 7);
    scanf("%d", &x);
    return r + total + y + pair.a + scratch[0] + x;
}
"""


@pytest.fixture
def scope() -> ScopeFilter:
    return ScopeFilter(CSourceIndex(SOURCE))


def visible(scope: ScopeFilter, func: str, var: str, line: int, var_type: str = "") -> bool:
    depth = 0 if func == "main" else 1
    return not scope.is_hidden(func, var, line, depth, var_type)


def test_parameters_are_alive_from_entry(scope: ScopeFilter) -> None:
    for name in ("a", "n", "target"):
        assert visible(scope, "binary_search", name, 2)


def test_multi_declarator_initializers_wait_for_their_line(scope: ScopeFilter) -> None:
    assert not visible(scope, "binary_search", "left", 2)
    assert not visible(scope, "binary_search", "right", 2)
    assert visible(scope, "binary_search", "left", 3)
    assert visible(scope, "binary_search", "right", 3)


def test_uninitialized_declaration_waits_for_first_assignment(scope: ScopeFilter) -> None:
    scope.sync_call_stack(["main", "binary_search"])
    assert not visible(scope, "binary_search", "mid", 3)
    assert not visible(scope, "binary_search", "mid", 4)
    assert not visible(scope, "binary_search", "mid", 5)
    scope.mark_executed(1, 5)
    assert visible(scope, "binary_search", "mid", 6)


def test_block_scoped_variable(scope: ScopeFilter) -> None:
    assert not visible(scope, "binary_search", "found", 5)
    assert not visible(scope, "binary_search", "found", 7)
    assert visible(scope, "binary_search", "found", 8)
    assert not visible(scope, "binary_search", "found", 10)


def test_for_header_scope_and_revisits(scope: ScopeFilter) -> None:
    scope.sync_call_stack(["main"])
    assert not visible(scope, "main", "i", 18)
    assert not visible(scope, "main", "i", 19)  # first arrival: init not executed
    assert visible(scope, "main", "i", 20)
    scope.mark_executed(0, 19)
    assert visible(scope, "main", "i", 19)  # loop back-edge
    assert not visible(scope, "main", "i", 22)  # after the closing brace


def test_braceless_for_scope_ends_with_statement(scope: ScopeFilter) -> None:
    scope.mark_executed(0, 22)
    assert visible(scope, "main", "k", 22)
    assert not visible(scope, "main", "k", 23)


def test_two_statements_on_one_line(scope: ScopeFilter) -> None:
    assert not visible(scope, "main", "y", 23)
    assert visible(scope, "main", "y", 24)
    assert not visible(scope, "main", "x", 24)  # first assigned via &x on line 26
    scope.mark_executed(0, 26)
    assert visible(scope, "main", "x", 27)


def test_fixed_arrays(scope: ScopeFilter) -> None:
    assert visible(scope, "main", "scratch", 17, "int [4]")
    assert not visible(scope, "main", "arr", 16, "int [6]")
    assert visible(scope, "main", "arr", 17, "int [6]")
    assert not visible(scope, "main", "arr", 15, "int [6]")


def test_aggregate_definition_does_not_leak_members(scope: ScopeFilter) -> None:
    scopes = scope.scopes_for("main")
    assert "pair" in scopes
    assert "a" not in scopes
    assert "b" not in scopes


def test_new_activation_resets_executed_lines(scope: ScopeFilter) -> None:
    scope.sync_call_stack(["main", "binary_search"])
    scope.mark_executed(1, 5)
    assert visible(scope, "binary_search", "mid", 6)
    scope.sync_call_stack(["main"])
    scope.sync_call_stack(["main", "binary_search"])
    assert not visible(scope, "binary_search", "mid", 5)
    assert scope.executed_lines(1) == frozenset()


def test_an_activation_entered_out_of_sight_assumes_its_earlier_lines_ran(
    scope: ScopeFilter,
) -> None:
    scope.sync_call_stack(["main", "binary_search"])
    scope.assume_executed_before(1, "binary_search", 6)  # a window opened on line 6
    assert scope.executed_lines(1) == frozenset(range(1, 6))
    assert visible(scope, "binary_search", "mid", 6)  # assigned on line 5, unseen
    assert scope.executed_lines(0) == frozenset()


def test_dwarf_fallback_for_unparsed_symbols() -> None:
    calls: list[str] = []

    def lookup(func: str) -> Mapping[str, tuple[int, bool]]:
        calls.append(func)
        return {"hidden_tmp": (5, False), "arg": (1, True)}

    scope = ScopeFilter(CSourceIndex(SOURCE), dwarf_lookup=lookup)
    assert scope.is_hidden("binary_search", "hidden_tmp", 4, 1)
    assert scope.is_hidden("binary_search", "hidden_tmp", 5, 1)
    assert not scope.is_hidden("binary_search", "hidden_tmp", 6, 1)
    assert not scope.is_hidden("binary_search", "arg", 1, 1)
    assert not scope.is_hidden("binary_search", "unknown", 3, 1)
    assert calls == ["binary_search"]


def test_dwarf_lookup_miss_is_contained() -> None:
    def miss(func: str) -> Mapping[str, tuple[int, bool]]:
        raise LookupError(func)

    scope = ScopeFilter(CSourceIndex(SOURCE), dwarf_lookup=miss)
    assert not scope.is_hidden("main", "ghost", 20, 0)


def test_dwarf_lookup_failure_is_not_swallowed() -> None:
    """Only a miss is contained: a dead debugger or a cancelled trace must surface."""

    class Aborted(Exception):
        pass

    def boom(func: str) -> Mapping[str, tuple[int, bool]]:
        raise Aborted(func)

    scope = ScopeFilter(CSourceIndex(SOURCE), dwarf_lookup=boom)
    with pytest.raises(Aborted):
        scope.is_hidden("main", "ghost", 20, 0)


DIRECTIVES = """\
int main(void) {
    int a = 1;
#define LIMIT 4
    int late;
#define RESET late = 0;
    int c = 3;
    late = LIMIT;
    return a + late + c;
}
"""


def test_a_directive_hides_neither_a_declaration_nor_its_first_assignment() -> None:
    scope = ScopeFilter(CSourceIndex(DIRECTIVES))
    assert scope.declaration_lines("main", "late") == [4]
    assert scope.declaration_lines("main", "c") == [6]
    for line in range(2, 8):
        scope.mark_executed(0, line - 1)
        assert not visible(scope, "main", "late", line), line  # stack garbage until line 7 ran
    scope.mark_executed(0, 7)
    assert visible(scope, "main", "late", 8)


COMPOUND = """\
int main(int argc, char **argv) {
    struct Point p = (struct Point){ .x = 1, .y = 2 };
    struct Point *q = &(struct Point){ .x = 1 };
    int *v = (int[]){ 1, 2 }, n = 2;
    p = (struct Point){ .x = 3 };
    if (argc > 1) {
        int inner = 1;
    }
    FOREACH(i, v) {
        int each = i;
    }
    switch (n) { case 2: { int deep = 1; } }
    int last = 4;
    return (struct Point){ .x = last }.x;
}
"""


def test_compound_literals_are_part_of_their_statement() -> None:
    scopes = ScopeFilter(CSourceIndex(COMPOUND)).scopes_for("main")
    spans = {
        name: (entry.decl_line, entry.block_start_line, entry.block_end_line)
        for name, entries in scopes.items()
        for entry in entries
        if not entry.is_param
    }
    assert spans == {
        "p": (2, 1, 15),
        "q": (3, 1, 15),
        "v": (4, 1, 15),
        "n": (4, 1, 15),
        "inner": (7, 6, 8),
        "each": (10, 9, 11),
        "deep": (12, 12, 12),
        "last": (13, 1, 15),
    }


BRANCHES = """\
int main(void) {
#if 1
    int n = 1;
#else
    int n;
#endif
    int used = n;
    n = 5;
    return n + used;
}
"""


def test_dwarf_picks_among_conditional_declarations_of_one_name() -> None:
    """C forbids two declarations of a name in one block: only one branch was compiled."""
    scope = ScopeFilter(CSourceIndex(BRANCHES), dwarf_lookup=lambda _: {"n": (3, False)})
    assert not visible(scope, "main", "n", 3)
    scope.mark_executed(0, 3)
    assert visible(scope, "main", "n", 7)  # not hidden until ``n = 5``
