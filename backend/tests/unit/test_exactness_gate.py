"""The hidden-roots gate: journal-covered lines stay exact, threads hide stack roots."""

from __future__ import annotations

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
from tracelab.inspect.snapshot_builder import build_inspectors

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
int main(void) {
    int *rows[3];
    int n = 0;
    char *line = malloc(4);
    size_t cap = 4;
    void *root = NULL;
    pthread_t t;
    char *end = NULL;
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
    qsort(rows, 3, sizeof rows[0], cmp);
    printf("%d\\n", n);
    forward(line);
    return 0;
}
"""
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
}


def _gate(mode: TraceMode = "into", source: str = SOURCE) -> ExactnessGate:
    index = CSourceIndex(source)
    ins = build_inspectors(
        Settings(workspace_root=Path("/nonexistent")),
        index,
        ScopeFilter(index),
        evaluator=None,  # type: ignore[arg-type]  # the gate sends no debugger command
        types=TypeResolver(lambda _: ""),
        mode=mode,
    )
    return ExactnessGate(ins)


def _frame() -> FrameSnapshot:
    variables = tuple(FrameVar(n, t, None, 0, "main") for n, t in VARIABLES.items())
    return FrameSnapshot(call_stack=("main",), variables=variables)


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
        "tdestroy(root, hook);",
        "qsort(rows, 3, sizeof rows[0], cmp);",
        "forward(line);",
    ],
)
def test_journal_covered_lines_keep_the_ledger_exact_and_roots_visible(text: str) -> None:
    heap = _check(text).ins.heap
    assert heap.exact
    assert heap.roots_hidden_reason is None


def test_over_mode_user_call_no_longer_marks_inexact() -> None:
    heap = _check("forward(line);", mode="over").ins.heap
    assert heap.exact
    assert heap.roots_hidden_reason is None


def test_call_through_expression_no_longer_marks_inexact() -> None:
    heap = _check("(*hook)(line);").ins.heap
    assert heap.exact
    assert heap.roots_hidden_reason is None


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
