from tracelab.analysis.buffer_bounds import BufferBoundsInferer
from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.context import StopContext, bind_to_scalars
from tracelab.analysis.index_cursors import IndexCursorAnalyzer
from tracelab.analysis.index_forest import is_self_indexed_buffer
from tracelab.analysis.matrix_access import MatrixAccessResolver
from tracelab.analysis.pointer_usage import address_taken_names, is_scalar_reference_pointer
from tracelab.analysis.scope_filter import ScopeFilter
from tracelab.analysis.value_origins import (
    OriginCandidate,
    find_origin_candidates,
    resolve_value_origins,
)
from tracelab.contracts.snapshot import ValueOrigin

QUICKSORT = """\
void swap(int *x, int *y) { int t = *x; *x = *y; *y = t; }

int partition(int *data, int lo, int hi) {
    int p = data[hi];
    int w = lo - 1;
    for (int r = lo; r < hi; r++) {
        if (data[r] < p) {
            w++;
            swap(&data[w], &data[r]);
        }
    }
    swap(&data[w + 1], &data[hi]);
    return w + 1;
}

void sort(int *data, int lo, int hi) {
    if (lo < hi) {
        int q = partition(data, lo, hi);
        sort(data, lo, q - 1);
        sort(data, q + 1, hi);
    }
}

int main(void) {
    int values[6] = {5, 2, 9, 1, 7, 3};
    int count = 6;
    sort(values, 0, count - 1);
    return values[0];
}
"""

GRID = """\
int main(void) {
    int grid[3][4];
    int rows = 3, cols = 4;
    for (int a = 0; a < rows; a++)
        for (int b = 0; b < cols; b++)
            grid[a][b] = (a == 0 || b == 0) ? 1 : grid[a - 1][b] + grid[a][b - 1];
    return grid[rows - 1][cols - 1];
}
"""

HEAP = """\
#include <stdlib.h>
typedef struct { int *slots; int capacity; int top; } Stack;
Stack *make(int cap) {
    Stack *s = malloc(sizeof(Stack));
    s->slots = malloc(cap * sizeof(int));
    s->capacity = cap;
    s->top = -1;
    return s;
}
void push(Stack *s, int v) { s->slots[++s->top] = v; }
int main(void) {
    int n = 5;
    int *buf = calloc(n, sizeof(int));
    for (int z = 0; z < n; z++) buf[z] = z;
    Stack *st = make(8);
    push(st, 3);
    free(buf);
    return 0;
}
"""

FOREST = """\
int up[8];
int root(int v) { while (v != up[v]) v = up[v]; return v; }
void join(int a, int b) { up[root(a)] = root(b); }
int main(void) {
    int other[8];
    for (int k = 0; k < 8; k++) { up[k] = k; other[k] = 2 * k; }
    join(1, 2);
    return other[1];
}
"""


def test_proven_cursors_ignore_names_and_value_loads() -> None:
    cursors = IndexCursorAnalyzer(CSourceIndex(QUICKSORT))
    proven = cursors.proven_indices("partition", "data")
    assert {"r", "w", "hi"} <= proven
    assert "p" not in proven  # p = data[hi] loads a value, it is not a cursor
    # ``lo`` reaches the cursors only through ``w = lo - 1``; it never subscripts
    # ``data`` and is never mutated, so it is not badged.
    assert "lo" not in proven
    assert cursors.proven_indices("main", "values") == frozenset()
    assert cursors.proven_indices("sort", "data") == frozenset()


def test_active_indices_bounds_and_caller_fallback() -> None:
    cursors = IndexCursorAnalyzer(CSourceIndex(QUICKSORT))
    ctx = StopContext("partition", 6, ("main", "sort", "partition"))
    active = cursors.active_indices(ctx, "data", {"r": 2, "w": -1, "hi": 5, "p": 3, "lo": 99}, 6)
    assert active == {"r": 2, "w": -1, "hi": 5}
    assert cursors.active_indices(ctx, "", {"r": 1}, 6) == {}
    assert cursors.active_indices(ctx, "data", {"r": 1}, 0) == {}
    # swap() never indexes ``data``; its callers do.
    swap_ctx = StopContext("swap", 1, ("main", "sort", "partition", "swap"))
    assert cursors.active_indices(swap_ctx, "data", {"r": 4}, 6) == {"r": 4}


def test_matrix_access_on_current_line_and_body() -> None:
    src = CSourceIndex(GRID)
    scopes = ScopeFilter(src)
    resolver = MatrixAccessResolver(src, scopes, IndexCursorAnalyzer(src))
    evaluated: list[str] = []

    def evaluate(expr: str) -> int | None:
        evaluated.append(expr)
        return None

    ctx = StopContext("main", 6, ("main",))
    access, active = resolver.resolve(
        ctx, "grid", num_rows=3, num_cols=4, scalars={"a": 1, "b": 2, "rows": 3}, evaluate=evaluate
    )
    assert access is not None
    assert (access.row_var, access.row_val, access.col_var, access.col_val) == ("a", 1, "b", 2)
    assert access.target_repr == "grid[a][b] -> grid[1][2]"
    assert list(active)[:2] == ["a", "b"]

    # On the declaration line nothing on the line itself counts.
    decl_ctx = StopContext("main", 2, ("main",))
    access2, _ = resolver.resolve(
        decl_ctx, "grid", num_rows=3, num_cols=4, scalars={}, evaluate=evaluate
    )
    assert access2 is not None
    assert access2.row_val is None


def test_matrix_subscripts_with_side_effects_are_never_evaluated() -> None:
    src = CSourceIndex("int main(void) {\n int m[2][2];\n m[next(0)][1] = 3;\n return 0;\n}\n")
    resolver = MatrixAccessResolver(src, ScopeFilter(src), IndexCursorAnalyzer(src))
    seen: list[str] = []

    def evaluate(expr: str) -> int | None:
        seen.append(expr)
        return 0

    ctx = StopContext("main", 3, ("main",))
    resolver.resolve(ctx, "m", num_rows=2, num_cols=2, scalars={}, evaluate=evaluate)
    assert "next(0)" not in seen


def test_buffer_bounds_inference_and_ledger() -> None:
    src = CSourceIndex(HEAP)
    cursors = IndexCursorAnalyzer(src)
    bounds = BufferBoundsInferer(
        src, cursors, max_struct_buffer_elements=64, max_array_elements=256
    )
    assert bounds.bound_candidates("slots")[0] == "cap"
    ctx = StopContext("push", 10, ("main", "push"))
    # ``top`` is a proven ->slots[...] cursor, ``capacity`` is a sibling scalar.
    assert bounds.infer(ctx, "slots", {"capacity": 8, "top": 0}, {}, "0x405000") == 8
    assert bounds.infer(ctx, "slots", {}, {}, "0x405000") == 8  # ledger hit
    bounds.forget("0x405000")
    assert bounds.infer(ctx, "slots", {"top": 2}, {}, "0x405000") == 3  # cursor + 1

    main_ctx = StopContext("main", 15, ("main",))
    assert bounds.bound_candidates("buf")[0] == "n"
    assert bounds.infer(main_ctx, "buf", {}, {"n": 5, "z": 2}) == 5
    assert bounds.infer(main_ctx, "buf", {}, {}) is None


def test_scalar_reference_pointers() -> None:
    src = CSourceIndex(QUICKSORT)
    assert is_scalar_reference_pointer(src.function_body("swap"), "x")
    assert is_scalar_reference_pointer(src.function_body("swap"), "y")
    assert not is_scalar_reference_pointer(src.function_body("partition"), "data")
    heap = CSourceIndex(HEAP)
    assert not is_scalar_reference_pointer(heap.function_body("main"), "buf")
    assert not is_scalar_reference_pointer("", "x")
    assert not is_scalar_reference_pointer("{ int k = a * b; }", "b")
    assert not is_scalar_reference_pointer("{ int k = f(a) * b; }", "b")
    assert is_scalar_reference_pointer("{ return *b; }", "b")
    assert is_scalar_reference_pointer("{ int k = a * *b; }", "b")


def test_self_indexed_forest_detection() -> None:
    src = CSourceIndex(FOREST)
    assert is_self_indexed_buffer(src.clean_text, "up")
    assert is_self_indexed_buffer(src.clean_text, "g->up")
    assert not is_self_indexed_buffer(src.clean_text, "other")
    assert not is_self_indexed_buffer(src.clean_text, "")


def test_value_origin_candidates() -> None:
    src = CSourceIndex(QUICKSORT)
    cands = find_origin_candidates(src.function_body("partition"))
    assert cands == {"p": (OriginCandidate("data", "hi"),)}
    assert find_origin_candidates("{ a[i] = b[j]; s->v = b[1]; x = b[i] + 1; y = m[i][j]; }") == {}


def test_value_origin_resolution() -> None:
    cands = {"p": (OriginCandidate("data", "hi"),)}
    data = [5, 2, 9, 1, 7, 3]

    def no_eval(expr: str) -> int | None:
        return None

    assert resolve_value_origins(cands, {"p": 3, "hi": 5}, {"data": data}, no_eval) == {
        "p": ValueOrigin(array="data", index=5)
    }
    # After a swap moved the value, the unique matching slot is used.
    moved = [2, 1, 3, 5, 7, 9]
    assert resolve_value_origins(cands, {"p": 3, "hi": 5}, {"data": moved}, no_eval) == {
        "p": ValueOrigin(array="data", index=2)
    }
    # Ambiguous values yield nothing rather than a guess.
    dupes = [3, 1, 3, 0, 0, 0]
    assert resolve_value_origins(cands, {"p": 3, "hi": 5}, {"data": dupes}, no_eval) == {}
    # Invisible array, pointer-valued scalar, or missing scalar: nothing.
    assert resolve_value_origins(cands, {"p": 3, "hi": 5}, {}, no_eval) == {}
    assert resolve_value_origins(cands, {"p": "0x4052a0"}, {"data": data}, no_eval) == {}
    assert resolve_value_origins(cands, {}, {"data": data}, no_eval) == {}


def test_value_origin_evaluates_compound_index_safely() -> None:
    cands = {"k": (OriginCandidate("a", "j - 1"), OriginCandidate("a", "f(j)"))}
    calls: list[str] = []

    def evaluate(expr: str) -> int | None:
        calls.append(expr)
        return 1 if expr == "j - 1" else 0

    origins = resolve_value_origins(cands, {"k": 8, "j": 2}, {"a": [4, 8, 8]}, evaluate)
    assert origins == {"k": ValueOrigin(array="a", index=1)}
    assert calls == ["j - 1"]


ROW_MATRIX = """#include <stdlib.h>
int main(void) {
    int rows = 3, cols = 4;
    int **grid = malloc(rows * sizeof(int *));
    for (int r = 0; r < rows; r++)
        grid[r] = malloc(cols * sizeof(int));
    return grid[rows - 1][cols - 1];
}
"""


def test_allocation_size_wins_over_subscript_use() -> None:
    src = CSourceIndex(ROW_MATRIX)
    cursors = IndexCursorAnalyzer(src)
    bounds = BufferBoundsInferer(
        src, cursors, max_struct_buffer_elements=64, max_array_elements=256
    )
    # ``rows`` appears in ``grid[rows - 1]`` (a proven subscript) yet sizes the allocation.
    assert "rows" in cursors.proven_indices("main", "grid")
    assert bounds.alloc_candidates("grid") == ["rows", "cols"]
    ctx = StopContext("main", 7, ("main",))
    assert bounds.infer(ctx, "grid", {}, {"rows": 3, "cols": 4, "r": 1}) == 3
    # Preprocessor lines never contribute ``< stdlib`` style bounds.
    assert "stdlib" not in bounds.bound_candidates("grid")


# --------------------------------------------------------------------------- caller frames
OUT_PARAMS = """\
void swap(int *a, int *b) { int t = *a; *a = *b; *b = t; }
void bump(int *p) { (*p)++; }
int main(void) {
    int x = 1, y = 2, n = 0, mask = 6, flags = 3, both = 0;
    int vals[3] = {0, 1, 2};
    int *cursor = &vals[1];
    swap(&x, &y);
    bump( & n);
    both = mask & flags;
    both = mask&&flags;
    char *raw = (char *)&mask;
    return x & y;
}
"""


def test_address_taken_locals_are_found_syntactically() -> None:
    body = CSourceIndex(OUT_PARAMS).function_body("main")
    # ``&vals[1]`` addresses an element, ``mask & flags`` / ``mask&&flags`` / ``x & y``
    # are binary operators; a cast before ``&`` still counts (a false positive is safe).
    assert address_taken_names(body) == frozenset({"x", "y", "n", "mask"})
    assert address_taken_names("{ p = &s.field; q = &node->next; }") == frozenset()
    assert address_taken_names("{ return &head; }") == frozenset({"head"})
    assert address_taken_names("") == frozenset()


def test_scalars_of_another_frame_are_bound_before_evaluation() -> None:
    sent: list[str] = []

    def evaluate(expr: str) -> int | None:
        sent.append(expr)
        return 7

    bound = bind_to_scalars(evaluate, {"i": 3, "j": 4})
    assert bound("i - 1") == 7
    assert bound("i * 5 + j") == 7
    assert bound("2 * 3") == 7
    assert sent == ["(3) - 1", "(3) * 5 + (4)", "2 * 3"]
    # Names that are not integer locals of that frame (macros, globals, calls) are
    # never evaluated: in the leaf frame they could mean something else.
    assert bound("n - 1") is None
    assert bound("f(i)") is None
    assert bound("INT_MAX") is None
    assert len(sent) == 3
