"""The hidden-roots gate: journal-covered lines stay exact, threads hide stack roots."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

import pytest

from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.scope_filter import ScopeFilter
from tracelab.config import Settings
from tracelab.contracts.protocol import TraceMode
from tracelab.contracts.snapshot import AllocationSite
from tracelab.dwarf.type_resolver import TypeResolver
from tracelab.gdb.frames import FrameSnapshot, FrameVar
from tracelab.inspect.exactness_gate import ExactnessGate

from .crawl_fakes import inspectors_with_crawler

SOURCE = """\
#define _GNU_SOURCE
#include <pthread.h>
#include <search.h>
#include <stdio.h>
#include <stdlib.h>
#include <threads.h>
static int cmp(const void *a, const void *b) { return *(const int *)a - *(const int *)b; }
static void release(void *p) { free(p); }
static void forward(void *p) { release(p); }
static void *worker(void *arg) { free(arg); return NULL; }
static int spawn(void *arg) { free(arg); return 0; }
static void keep(void *p) { putenv(p); }
static void hand_over(void *p) { ops.put(p); }
struct Cfg { char *name; };
static void (*shared)(void *);
static int shared_count;
int main(void) {
    int *rows[3];
    int n = 0;
    char *line = malloc(4);
    size_t cap = 4;
    void *root = NULL;
    pthread_t t;
    char *end = NULL;
    struct Cfg *cfg = NULL;
    void (*hook)(void *) = release;
    for (int i = 0; i < 3; i++) rows[i] = malloc(16);
    for (int i = 0; i < 3; i++) free(rows[i]);
    while (line) { free(line); line = NULL; }
    for (int i = 0; i < 3; i++) {
    line = reallocarray(line, 8, 2);
    getline(&line, &cap, stdin);
    scanf("%d", &n);
    n = strtol(line, &end, 10);
    tdestroy(root, release);
    tdestroy(root, forward);
    tdestroy(root, free);
    tdestroy(root, hook);
    pthread_create(&t, NULL, worker, line);
    thrd_create(&t, spawn, line);
    (*hook)(line);
    hook(line);
    qsort(rows, 3, sizeof rows[0], cmp);
    printf("%d\\n", n);
    forward(line);
    putenv(line);
    setvbuf(stdout, line, _IOFBF, 4);
    tsearch(strdup(line), &root, cmp);
    keep(line);
    tdestroy(root, keep);
    putenv(cfg->name);
    argz_add(&line, &cap, end);
    for (int i = 0; i < 3; i++) putenv(rows[i]);
    ops.free(line);
    pick()(line);
    hand_over(line);
    putenv((*maker)());
    argz_add(&rows[n++], &cap, end);
    qsort(rows, 3, sizeof rows[0], keep);
    bsearch(line, rows, 3, 8, &keep);
    qsort(rows, 3, sizeof rows[0], n ? cmp : keep);
    qsort(rows, 3, sizeof rows[0], hook);
    tdestroy(root, drop);
    tdestroy(root, shared);
    tdestroy(root, &shared_count);
    shared(line);
    putenv(grid);
    return 0;
}
"""
PLAIN = SOURCE.replace("{ putenv(p); }", "{ (void)p; }")
"""No user function hands memory to a retaining library it names."""
INERT = PLAIN.replace("{ ops.put(p); }", "{ (void)p; }")
"""Nor does any call through a pointer, which may hold one."""
LINES = {text.strip(): n for n, text in enumerate(SOURCE.splitlines(), start=1)}
VARIABLES = {
    "rows": "int *[3]",
    "n": "int",
    "line": "char *",
    "cap": "size_t",
    "root": "void *",
    "t": "pthread_t",
    "end": "char *",
    "hook": "void (*)(void *)",
    "cfg": "struct Cfg *",
    "drop": "Release",
    "grid": "int (*)[4]",
}
VALUES = {"line": '(char *) 0x405014 "text"', "cfg": "0x0", "grid": "(int (*)[4]) 0x405010"}
PTYPES = {
    "Release": "type = void (*)(void *)",
    "shared": "type = void (*)(void *)",
    "shared_count": "type = int",
}
BLOCK = 0x405010


class FakeEvaluator:
    def __init__(self, values: dict[str, str | None] | None = None) -> None:
        self.values = values or {}
        self.batches: list[list[str]] = []

    def evaluate_many(self, exprs: Iterable[str]) -> dict[str, str | None]:
        listed = list(exprs)
        self.batches.append(listed)
        return {e: self.values.get(e) for e in listed}


def _gate(
    mode: TraceMode = "into", source: str = SOURCE, evaluator: FakeEvaluator | None = None
) -> ExactnessGate:
    index = CSourceIndex(source)
    ins = inspectors_with_crawler(
        Settings(workspace_root=Path("/nonexistent")),
        index,
        ScopeFilter(index),
        evaluator=evaluator or FakeEvaluator(),  # type: ignore[arg-type]
        types=TypeResolver(lambda name: PTYPES.get(name, "")),
        mode=mode,
    )
    return ExactnessGate(ins)


def _frame(stack: tuple[str, ...] = ("main",)) -> FrameSnapshot:
    variables = tuple(FrameVar(n, t, VALUES.get(n), 0, "main") for n, t in VARIABLES.items())
    return FrameSnapshot(call_stack=stack, variables=variables)


def _check(text: str, mode: TraceMode = "into", source: str = SOURCE) -> ExactnessGate:
    gate = _gate(mode, source)
    gate.check(LINES[text], _frame())
    return gate


@pytest.mark.parametrize(
    "text",
    [
        "for (int i = 0; i < 3; i++) rows[i] = malloc(16);",
        "for (int i = 0; i < 3; i++) free(rows[i]);",
        "while (line) { free(line); line = NULL; }",
        "line = reallocarray(line, 8, 2);",
        "getline(&line, &cap, stdin);",
        'scanf("%d", &n);',
        "tdestroy(root, release);",
        "tdestroy(root, forward);",
        "tdestroy(root, free);",
        "qsort(rows, 3, sizeof rows[0], cmp);",
        "forward(line);",
    ],
)
def test_journal_covered_lines_keep_the_ledger_exact_and_roots_visible(text: str) -> None:
    heap = _check(text, source=PLAIN).ins.heap
    assert heap.exact
    assert heap.roots_hidden_reason is None


def test_over_mode_user_call_no_longer_marks_inexact() -> None:
    heap = _check("forward(line);", mode="over", source=PLAIN).ins.heap
    assert heap.exact
    assert heap.roots_hidden_reason is None


def test_call_through_expression_no_longer_marks_inexact() -> None:
    heap = _check("(*hook)(line);", source=PLAIN).ins.heap
    assert heap.exact
    assert heap.roots_hidden_reason is None


@pytest.mark.parametrize(
    "text",
    [
        "(*hook)(line);",
        "tdestroy(root, hook);",
        "ops.free(line);",
        "pick()(line);",
        "qsort(rows, 3, sizeof rows[0], hook);",
        "tdestroy(root, drop);",
    ],
)
def test_a_function_pointer_hides_roots_once_a_user_function_retains(text: str) -> None:
    heap = _check(text).ins.heap
    assert heap.exact
    assert heap.roots_hidden_reason == (
        f"a function pointer may hand memory to a library unseen at line {LINES[text]}"
    )


@pytest.mark.parametrize(
    ("text", "callee"),
    [
        ("pthread_create(&t, NULL, worker, line);", "pthread_create"),
        ("thrd_create(&t, spawn, line);", "thrd_create"),
    ],
)
def test_pthread_create_hides_roots_but_keeps_exact(text: str, callee: str) -> None:
    heap = _check(text).ins.heap
    assert heap.exact
    first = f"{callee}() started a thread at line {LINES[text]}"
    assert heap.roots_hidden_reason == first
    heap.hide_roots("a later reason")
    assert heap.roots_hidden_reason == first  # sticky: the first reason is kept


def test_a_user_function_named_like_a_thread_call_hides_nothing() -> None:
    source = SOURCE.replace(
        "static void *worker",
        "static int thrd_create(void *a, void *b, void *c) { return 0; }\nstatic void *worker",
    )
    lines = {t.strip(): n for n, t in enumerate(source.splitlines(), start=1)}
    gate = _gate(source=source)
    gate.check(lines["thrd_create(&t, spawn, line);"], _frame())
    assert gate.ins.heap.roots_hidden_reason is None


@pytest.mark.parametrize(
    "declaration",
    [
        "static _Thread_local char *slot;",
        "static __thread char *slot;",
        "thread_local char *slot;",
    ],
)
def test_thread_local_source_hides_roots_from_first_step(declaration: str) -> None:
    gate = _gate(source=SOURCE.replace("int main(void) {", f"{declaration}\nint main(void) {{"))
    assert gate.ins.heap.exact
    assert gate.ins.heap.roots_hidden_reason == "the program declares thread-local variables"


def test_thread_local_words_in_comments_or_strings_hide_nothing() -> None:
    gate = _gate(source=SOURCE.replace("int main(void) {", "/* __thread */\nint main(void) {"))
    assert gate.ins.heap.roots_hidden_reason is None


def test_allocator_returning_a_live_tracked_block_makes_the_ledger_inexact() -> None:
    heap = _gate().ins.heap
    site = AllocationSite(line=13, function="main", size=4, step=2)
    heap.record_allocation("0x405010", 4, site)
    assert heap.exact
    heap.record_allocation("0x405010", 4, site.model_copy(update={"step": 7}))
    assert heap.inexact_reason == "allocator returned live block 0x405010 at step 7"


def test_allocator_reusing_a_freed_block_keeps_the_ledger_exact() -> None:
    heap = _gate().ins.heap
    site = AllocationSite(line=13, function="main", size=4, step=2)
    heap.record_allocation("0x405010", 4, site)
    heap.mark_freed("0x405010", 3, freed_by="line")
    heap.record_allocation("0x405010", 4, site.model_copy(update={"step": 5}))
    assert heap.exact


# --------------------------------------------------------------------------- pinning
def _tracked(gate: ExactnessGate, *addresses: int) -> None:
    for n, address in enumerate(addresses):
        site = AllocationSite(line=13, function="main", size=16, step=n)
        gate.ins.heap.record_allocation(hex(address), 16, site)


def _pinned(gate: ExactnessGate) -> dict[str, str]:
    return {b.address: b.pinned for b in gate.ins.heap.blocks() if b.pinned is not None}


def test_value_handed_to_putenv_pins_its_block_from_the_frame() -> None:
    evaluator = FakeEvaluator()
    gate = _gate(evaluator=evaluator)
    _tracked(gate, BLOCK, 0x406000)
    gate.check(LINES["putenv(line);"], _frame())
    line = LINES["putenv(line);"]
    assert _pinned(gate) == {hex(BLOCK): f"putenv() may keep it (line {line})"}
    assert evaluator.batches == []  # the interior pointer came from the frame
    assert gate.ins.heap.roots_hidden_reason is None


def test_values_missing_from_the_frame_are_evaluated_in_one_batch() -> None:
    evaluator = FakeEvaluator({"stdout": "(FILE *) 0x7ffff7e1a780", "_IOFBF": None})
    gate = _gate(evaluator=evaluator)
    _tracked(gate, BLOCK)
    gate.check(LINES["setvbuf(stdout, line, _IOFBF, 4);"], _frame())
    assert evaluator.batches == [["stdout", "_IOFBF"]]
    assert set(_pinned(gate)) == {hex(BLOCK)}


def test_a_dereference_of_a_null_frame_pointer_is_never_evaluated() -> None:
    evaluator = FakeEvaluator()
    gate = _gate(evaluator=evaluator)
    gate.check(LINES["putenv(cfg->name);"], _frame())
    assert evaluator.batches == []


def test_an_argument_with_side_effects_is_never_evaluated() -> None:
    """GDB would run ``maker`` and step ``n`` in the traced program itself."""
    for text in ("putenv((*maker)());", "argz_add(&rows[n++], &cap, end);"):
        evaluator = FakeEvaluator()
        gate = _gate(evaluator=evaluator)
        _tracked(gate, BLOCK)
        gate.check(LINES[text], _frame())
        sent = [expr for batch in evaluator.batches for expr in batch]
        assert not [expr for expr in sent if "(" in expr or "++" in expr]


def test_a_value_made_through_a_pointer_pins_what_the_line_allocates() -> None:
    gate = _gate()
    gate.check(LINES["putenv((*maker)());"], _frame())
    _tracked(gate, BLOCK)
    gate.settle(_frame(), (BLOCK,))
    assert set(_pinned(gate)) == {hex(BLOCK)}


def test_a_computed_argument_pins_what_the_line_allocates_until_its_frame_resumes() -> None:
    gate = _gate()
    gate.check(LINES["tsearch(strdup(line), &root, cmp);"], _frame())
    _tracked(gate, 0x406000, 0x406100)
    gate.settle(_frame(("main", "helper")), (0x406000,))  # still inside the line's callee
    gate.settle(_frame(), (0x406100,))  # back in main: the line is done
    _tracked(gate, 0x406200)
    gate.settle(_frame(), (0x406200,))
    assert set(_pinned(gate)) == {"0x406000", "0x406100"}


def test_retaining_helper_hides_roots_only_when_stepped_over() -> None:
    assert _check("keep(line);").ins.heap.roots_hidden_reason is None
    gate = _check("keep(line);", mode="over")
    assert gate.ins.heap.roots_hidden_reason == (
        f"keep() may hand memory to a library unseen at line {LINES['keep(line);']}"
    )


def test_a_stepped_over_helper_calling_through_a_pointer_may_reach_the_library() -> None:
    """``ops.put`` may be ``putenv``: nothing in the source says otherwise."""
    heap = _check("hand_over(line);", mode="over", source=PLAIN).ins.heap
    assert heap.roots_hidden_reason == (
        f"hand_over() may hand memory to a library unseen at line {LINES['hand_over(line);']}"
    )
    # Seen call by call in ``into`` mode, it is no function a pointer could hide.
    assert _check("hand_over(line);", source=PLAIN).ins.heap.roots_hidden_reason is None
    assert _check("(*hook)(line);", source=PLAIN).ins.heap.roots_hidden_reason is None


def test_a_call_through_a_pointer_in_over_mode_may_run_a_retaining_function() -> None:
    """Nothing it does is seen, so there its own calls through a pointer count too."""
    for text in ("(*hook)(line);", "hook(line);"):
        heap = _check(text, mode="over", source=PLAIN).ins.heap
        assert heap.roots_hidden_reason == (
            f"a function pointer may hand memory to a library unseen at line {LINES[text]}"
        )
        assert _check(text, mode="over", source=INERT).ins.heap.roots_hidden_reason is None


def test_a_retaining_function_header_is_no_call() -> None:
    gate = _check("static void keep(void *p) { putenv(p); }", mode="over")
    assert gate.ins.heap.roots_hidden_reason is None


@pytest.mark.parametrize(
    "text",
    [
        "qsort(rows, 3, sizeof rows[0], keep);",
        "bsearch(line, rows, 3, 8, &keep);",
        "qsort(rows, 3, sizeof rows[0], n ? cmp : keep);",
    ],
)
def test_a_retaining_callback_hides_roots_whatever_library_call_runs_it(text: str) -> None:
    """``qsort`` keeps nothing it is handed; the callback it runs unseen may."""
    assert _check(text).ins.heap.roots_hidden_reason == (
        f"keep() may hand memory to a library unseen at line {LINES[text]}"
    )
    assert _check(text, source=PLAIN).ins.heap.roots_hidden_reason is None


def test_a_pointer_to_an_array_is_pinned_like_any_block() -> None:
    """``int (*)[4]`` is data, however much it is spelled like a function pointer."""
    gate = _gate()
    _tracked(gate, BLOCK)
    gate.check(LINES["putenv(grid);"], _frame())
    assert set(_pinned(gate)) == {hex(BLOCK)}
    assert gate.ins.heap.roots_hidden_reason is None


@pytest.mark.parametrize(
    "text",
    [
        "tdestroy(root, hook);",
        "tdestroy(root, drop);",
        "qsort(rows, 3, sizeof rows[0], hook);",
    ],
)
def test_a_callback_held_in_a_variable_is_judged_like_one_handed_by_name(text: str) -> None:
    """The library runs it unseen, so its own calls through a pointer count as retaining."""
    assert _check(text, source=PLAIN).ins.heap.roots_hidden_reason == (
        f"a function pointer may hand memory to a library unseen at line {LINES[text]}"
    )
    heap = _check(text, source=INERT).ins.heap
    assert heap.exact
    assert heap.roots_hidden_reason is None


def test_a_callback_held_in_a_global_is_judged_like_one_held_in_a_local() -> None:
    text = "tdestroy(root, shared);"
    assert _check(text, "into", PLAIN).ins.heap.roots_hidden_reason == (
        f"a function pointer may hand memory to a library unseen at line {LINES[text]}"
    )
    assert _check(text, "into", INERT).ins.heap.roots_hidden_reason is None
    assert (
        _check("tdestroy(root, &shared_count);", "into", PLAIN).ins.heap.roots_hidden_reason is None
    )


def test_a_call_through_a_global_pointer_runs_unseen_in_over_mode_only() -> None:
    text = "shared(line);"
    assert _check(text, "over", PLAIN).ins.heap.roots_hidden_reason == (
        f"a function pointer may hand memory to a library unseen at line {LINES[text]}"
    )
    assert _check(text, "into", PLAIN).ins.heap.roots_hidden_reason is None


def test_retaining_callback_hides_roots() -> None:
    gate = _check("tdestroy(root, keep);")
    assert gate.ins.heap.roots_hidden_reason == (
        f"keep() may hand memory to a library unseen at line {LINES['tdestroy(root, keep);']}"
    )
    assert _check("tdestroy(root, release);").ins.heap.roots_hidden_reason is None


def test_a_tracked_block_handed_by_address_to_argz_ends_exactness() -> None:
    gate = _gate()
    _tracked(gate, BLOCK)
    text = "argz_add(&line, &cap, end);"
    gate.check(LINES[text], _frame())
    assert gate.ins.heap.inexact_reason == (
        f"a library may reallocate line out of sight at line {LINES[text]}"
    )


def test_an_untracked_pointer_handed_to_argz_keeps_the_ledger_exact() -> None:
    gate = _check("argz_add(&line, &cap, end);")
    assert gate.ins.heap.exact


def test_a_value_the_line_computes_is_read_again_when_its_frame_resumes() -> None:
    """``s = strdup(x); putenv(s);``: before the line ``line`` holds no tracked block."""
    gate = _gate()
    text = "putenv(line);"
    before = FrameSnapshot(
        call_stack=("main",), variables=(FrameVar("line", "char *", "0x0", 0, "main"),)
    )
    gate.check(LINES[text], before)
    _tracked(gate, BLOCK)  # the line allocated it
    gate.settle(_frame(("main", "helper")), (BLOCK,))  # a deeper stop: not yet
    assert _pinned(gate) == {}
    gate.settle(_frame(), (BLOCK,))
    assert _pinned(gate) == {hex(BLOCK): f"putenv() may keep it (line {LINES[text]})"}


def test_a_one_line_loop_handing_indexed_values_hides_roots() -> None:
    text = "for (int i = 0; i < 3; i++) putenv(rows[i]);"
    gate = _check(text)
    assert gate.ins.heap.exact
    assert gate.ins.heap.roots_hidden_reason == (
        f"a one-line loop hands a library values no stop shows at line {LINES[text]}"
    )
