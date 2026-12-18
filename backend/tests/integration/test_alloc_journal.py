"""The allocator journal shim, exercised by running instrumented programs directly."""

from __future__ import annotations

import os
import re
import shutil
import struct
import subprocess
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import pytest

from tracelab.config import Settings
from tracelab.heap.journal import (
    EventKind,
    JournalBatch,
    JournalEvent,
    JournalReader,
    LostFlag,
    create_journal,
)
from tracelab.sandbox.alloc_shim import (
    JOURNAL_ENV,
    JOURNAL_NAME,
    SHIM_CFLAGS,
    WRAPPED_SYMBOLS,
    shim_sources,
)
from tracelab.sandbox.compiler import CompileResult, compile_c
from tracelab.sandbox.limits import ProcessLimits, prlimit_available
from tracelab.sandbox.workspace import session_workspace

from .conftest import fixture_source

pytestmark = pytest.mark.integration

MALLOC_FAMILY = {EventKind.MALLOC, EventKind.CALLOC}


@dataclass
class Run:
    batch: JournalBatch
    stdout: str
    returncode: int

    @property
    def events(self) -> tuple[JournalEvent, ...]:
        return self.batch.events


def _compile(workdir: Path, name: str, settings: Settings, *, instrument: bool) -> CompileResult:
    compiled = compile_c(fixture_source(name), workdir, settings, instrument=instrument)
    assert compiled.ok, compiled.diagnostics
    assert compiled.instrumented is instrument
    return compiled


def _execute(
    binary: Path,
    workdir: Path,
    settings: Settings,
    *,
    journal: bool = True,
    capacity: int = 1024,
    stdin: str = "",
    no_aslr: bool = False,
    extra_env: dict[str, str] | None = None,
) -> Run:
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), **(extra_env or {})}
    path = workdir / JOURNAL_NAME
    if journal:
        create_journal(path, capacity)
        env[JOURNAL_ENV] = str(path)
    argv = [str(binary)]
    if prlimit_available():
        argv = ProcessLimits.for_inferior(settings).prlimit_argv() + argv
    if no_aslr:
        argv = ["setarch", os.uname().machine, "-R", *argv]
    proc = subprocess.run(
        argv,
        input=stdin,
        capture_output=True,
        text=True,
        env=env,
        cwd=workdir,
        timeout=20,
        check=False,
    )
    if not journal:
        empty = JournalBatch(events=(), attached=False, lost=LostFlag(0), corrupt=None)
        return Run(empty, proc.stdout, proc.returncode)
    with JournalReader(path) as reader:
        batch = reader.read_new()
    assert batch.corrupt is None
    assert not batch.in_flight  # every wrapper call finished before the exit
    return Run(batch, proc.stdout, proc.returncode)


def _run(name: str, settings: Settings, **kwargs: object) -> Run:
    with session_workspace(settings.workspace_root) as workdir:
        compiled = _compile(workdir, name, settings, instrument=True)
        run = _execute(compiled.binary_path, workdir, settings, **kwargs)  # type: ignore[arg-type]
    assert run.returncode == 0, run.stdout
    return run


def _kinds(run: Run) -> list[EventKind]:
    return [event.kind for event in run.events]


def test_direct_calls_are_journaled_with_exact_sizes(settings: Settings) -> None:
    run = _run("journal_shim_sizes.c", settings)
    assert run.batch.attached
    assert run.batch.lost == LostFlag(0)
    allocs = [e for e in run.events if e.kind in MALLOC_FAMILY]
    assert [(e.kind, e.size) for e in allocs] == [
        (EventKind.MALLOC, 6),
        (EventKind.CALLOC, 24),
        (EventKind.MALLOC, 12),
        (EventKind.MALLOC, 8),
        (EventKind.MALLOC, 0),
    ]
    assert all(e.result != 0 and not e.failed for e in allocs)
    frees = [e.arg for e in run.events if e.kind is EventKind.FREE]
    assert sorted(frees) == sorted(e.result for e in allocs)
    # consume(malloc(8)) frees its block before malloc(0) runs.
    assert _kinds(run)[4] is EventKind.FREE
    assert all(e.caller != 0 for e in run.events)


def test_realloc_edge_cases(settings: Settings) -> None:
    run = _run("journal_shim_realloc.c", settings)
    a, b, blocker, c, d, e, e_null, f_null = run.stdout.split()
    assert (e_null, f_null) == ("1", "1")
    reallocs = [ev for ev in run.events if ev.kind is EventKind.REALLOC]
    grow, move, zero, huge = reallocs
    assert (grow.arg, grow.result, grow.size) == (int(a, 16), int(b, 16), 40)
    assert grow.result == grow.arg  # in-place growth against the top chunk
    assert (move.arg, move.result, move.size) == (int(b, 16), int(c, 16), 4096)
    assert move.result != move.arg
    assert int(blocker, 16) not in (move.arg, move.result)
    # gcc folds realloc(NULL, n) into malloc(n), even at -O0.
    fresh = next(ev for ev in run.events if ev.result == int(d, 16) and ev.size == 16)
    assert fresh.kind in (EventKind.MALLOC, EventKind.REALLOC)
    assert fresh.arg == 0
    assert (zero.arg, zero.result, zero.size, zero.failed) == (int(d, 16), 0, 0, False)
    assert int(e, 16) == 0
    assert (huge.arg, huge.result, huge.size, huge.failed) == (int(c, 16), 0, 1 << 40, True)


def test_ownership_transfer_calls(settings: Settings) -> None:
    long_line = "x" * 200
    run = _run("journal_shim_ownership.c", settings, stdin=f"short\n{long_line}\n")
    printed = [int(line.split("=")[1]) for line in run.stdout.splitlines() if line[:2] == "n="]
    by_kind: dict[EventKind, list[JournalEvent]] = {}
    for event in run.events:
        by_kind.setdefault(event.kind, []).append(event)
    assert [e.size for e in by_kind[EventKind.STRDUP]] == [4]
    assert [e.size for e in by_kind[EventKind.STRNDUP]] == [3]
    getdelim = by_kind[EventKind.GETDELIM]
    assert len(getdelim) == 2  # first allocation, then growth for the long line
    assert getdelim[0].arg == 0
    assert getdelim[1].arg == getdelim[0].result
    assert [e.size for e in getdelim] == sorted(set(printed))
    assert [e.size for e in by_kind[EventKind.ASPRINTF]] == [6]
    assert [e.size for e in by_kind[EventKind.REALLOCARRAY]] == [40]
    realpath_size = int(run.stdout.split("realpath=")[1].split()[0])
    assert [e.size for e in by_kind[EventKind.REALPATH]] == [realpath_size]
    live: set[int] = set()
    for event in run.events:
        if event.kind is EventKind.FREE:
            live.discard(event.arg)
        else:
            live.discard(event.arg)
            live.add(event.result)
    assert live == set()


def test_libc_internal_allocations_are_invisible(settings: Settings) -> None:
    run = _run("journal_shim_stdio.c", settings)
    assert "stdio only" in run.stdout
    assert run.batch.attached
    assert run.events == ()


def test_one_line_free_loop_journals_each_free(settings: Settings) -> None:
    run = _run("journal_shim_loop_free.c", settings)
    assert _kinds(run) == [EventKind.MALLOC] * 3 + [EventKind.FREE] * 3
    assert [e.size for e in run.events[:3]] == [8, 9, 10]


def test_callback_free_is_journaled(settings: Settings) -> None:
    run = _run("journal_shim_callback.c", settings)
    copies = [e.result for e in run.events if e.kind is EventKind.STRDUP]
    frees = [e.arg for e in run.events if e.kind is EventKind.FREE]
    assert len(copies) == 8
    assert sorted(frees) == sorted(copies)


def test_threads_commit_every_record(settings: Settings) -> None:
    run = _run("journal_shim_threads.c", settings, capacity=4096)
    assert run.batch.lost == LostFlag(0)
    assert len(run.events) == 1600
    live: set[int] = set()
    for event in run.events:
        if event.kind is EventKind.MALLOC:
            assert event.result not in live
            live.add(event.result)
        else:
            assert event.kind is EventKind.FREE
            live.remove(event.arg)
    assert live == set()


def test_forked_child_does_not_journal(settings: Settings) -> None:
    run = _run("journal_shim_fork.c", settings)
    assert [(e.kind, e.size) for e in run.events] == [(EventKind.MALLOC, 32)]
    assert run.batch.lost == LostFlag(0)


def test_overflow_sets_lost_flag(settings: Settings) -> None:
    with session_workspace(settings.workspace_root) as workdir:
        compiled = _compile(workdir, "journal_shim_overflow.c", settings, instrument=True)
        run = _execute(compiled.binary_path, workdir, settings, capacity=8)
        raw = (workdir / JOURNAL_NAME).read_bytes()
    assert run.returncode == 0
    # The shim itself sets the overflow bit in the header (not only the reader).
    assert struct.unpack_from("<I", raw, 32)[0] & LostFlag.OVERFLOW
    assert struct.unpack_from("<Q", raw, 24)[0] == 40  # every call still reserved a slot
    assert LostFlag.OVERFLOW in run.batch.lost
    assert len(run.events) == 8


def test_missing_env_runs_unjournaled(settings: Settings) -> None:
    with session_workspace(settings.workspace_root) as workdir:
        compiled = _compile(workdir, "journal_shim_stdio.c", settings, instrument=True)
        plain = _execute(compiled.binary_path, workdir, settings, journal=False)
        journaled = _execute(compiled.binary_path, workdir, settings)
    assert plain.returncode == 0
    assert plain.stdout == journaled.stdout


def test_the_shim_learns_the_process_tcache_key_without_journaling_it(
    settings: Settings,
) -> None:
    """glibc >= 2.34 (host and the Ubuntu 24.04 image) keys tcache entries with a random
    word, which nearly always lies past the user address space."""
    runs = [_run("journal_shim_stdio.c", settings) for _ in range(2)]
    keys = [run.batch.tcache_key for run in runs]
    assert all(key is not None and key > 0 for key in keys)
    assert keys[0] != keys[1]  # random per process
    assert all(run.events == () for run in runs)


def test_a_disabled_tcache_leaves_the_key_unknown(settings: Settings) -> None:
    """With no tcache, the probe chunk goes to a fastbin: its second word stays 0."""
    run = _run(
        "journal_shim_stdio.c",
        settings,
        extra_env={"GLIBC_TUNABLES": "glibc.malloc.tcache_count=0"},
    )
    assert run.batch.attached
    assert run.batch.tcache_key is None


def test_the_frame_wipe_keeps_no_stack_canary(tmp_path: Path) -> None:
    """``-fstack-protector-strong`` (the distro default) would store the process's random
    canary in the very frame the wipe clears, where the program's locals read it later."""
    shim = tmp_path / "shim"
    shim.mkdir()
    for name, data in shim_sources().items():
        (shim / name).write_bytes(data)
    flags = [flag for flag in SHIM_CFLAGS if flag != "-c"]
    asm = tmp_path / "alloc_journal.s"
    subprocess.run(
        ["gcc", "-S", *flags, "-o", str(asm), str(shim / "alloc_journal.c")],
        check=True,
        capture_output=True,
        timeout=60,
    )
    text = asm.read_text()
    body = re.search(
        r"^clear_allocator_frames:\n(.*?)^\s*\.size\s+clear_allocator_frames", text, re.M | re.S
    )
    assert body is not None, "clear_allocator_frames was inlined or renamed"
    assert "explicit_bzero" in body.group(1)
    assert "__stack_chk" not in body.group(1)
    assert "%fs:" not in body.group(1)


def test_constructor_allocation_is_never_silently_missed(settings: Settings) -> None:
    run = _run("journal_constructor.c", settings)
    mallocs = [e for e in run.events if e.kind is EventKind.MALLOC and e.size == 48]
    assert mallocs or LostFlag.BEFORE_ATTACH in run.batch.lost


def test_allocation_before_the_shim_attaches_marks_the_journal_lost(settings: Settings) -> None:
    run = _run("journal_constructor_early.c", settings)
    assert LostFlag.BEFORE_ATTACH in run.batch.lost
    assert run.batch.attached


def test_cross_thread_address_reuse_is_journaled_in_causal_order(settings: Settings) -> None:
    # One arena and no tcache: a block freed by the consumer is soon reused by main.
    tunables = {"GLIBC_TUNABLES": "glibc.malloc.tcache_count=0:glibc.malloc.arena_max=1"}
    run = _run("journal_shim_handoff.c", settings, capacity=4096, extra_env=tunables)
    assert run.batch.lost == LostFlag(0)
    live: set[int] = set()
    reused = 0
    seen: set[int] = set()
    for event in run.events:
        if event.kind is EventKind.MALLOC:
            assert event.result not in live
            reused += event.result in seen
            seen.add(event.result)
            live.add(event.result)
        else:
            live.remove(event.arg)
    assert live == set()
    assert reused > 0


def test_audit_binary_has_no_wrap_symbols(settings: Settings) -> None:
    if shutil.which("nm") is None:
        pytest.skip("nm is required")
    with session_workspace(settings.workspace_root) as workdir:
        plain = _compile(workdir, "journal_shim_sizes.c", settings, instrument=False)
        plain_symbols = subprocess.run(
            ["nm", str(plain.binary_path)], capture_output=True, text=True, check=True
        ).stdout
        traced = _compile(workdir, "journal_shim_sizes.c", settings, instrument=True)
        traced_symbols = subprocess.run(
            ["nm", str(traced.binary_path)], capture_output=True, text=True, check=True
        ).stdout
    # Only the shim's symbols: arm64 glibc's own crt1.o defines a local ``__wrap_main``.
    shim = {f"__wrap_{symbol}" for symbol in WRAPPED_SYMBOLS}
    assert not shim.intersection(_symbol_names(plain_symbols))
    assert shim <= _symbol_names(traced_symbols)


def _symbol_names(nm_output: str) -> set[str]:
    return {line.split()[-1] for line in nm_output.splitlines() if line.split()}


def test_instrumented_heap_addresses_are_deterministic(settings: Settings) -> None:
    if shutil.which("setarch") is None:
        pytest.skip("setarch is required")
    with session_workspace(settings.workspace_root) as workdir:
        compiled = _compile(workdir, "journal_shim_sizes.c", settings, instrument=True)
        runs = [_execute(compiled.binary_path, workdir, settings, no_aslr=True) for _ in range(2)]
    if any(run.returncode != 0 for run in runs):
        pytest.skip("personality(ADDR_NO_RANDOMIZE) is not permitted here")
    first, second = ([e.result for e in run.events] for run in runs)
    assert first == second
    assert Counter(_kinds(runs[0])) == Counter(_kinds(runs[1]))


@pytest.mark.skipif(shutil.which("valgrind") is None, reason="valgrind is required")
def test_getline_never_reads_a_size_the_program_left_unset(settings: Settings) -> None:
    with session_workspace(settings.workspace_root) as workdir:
        compiled = _compile(workdir, "journal_getline_failure.c", settings, instrument=True)
        proc = subprocess.run(
            ["valgrind", "-q", "--error-exitcode=9", str(compiled.binary_path)],
            capture_output=True,
            text=True,
            cwd=workdir,
            timeout=30,
            check=False,
        )
    assert proc.stdout == "-1\n"
    assert proc.returncode == 0, proc.stderr


USER_DEFINED = {
    "strdup": """char *strdup(const char *s) {
    char *copy = malloc(strlen(s) + 1);
    return strcpy(copy, s);
}
int main(void) { free(strdup("abc")); return 0; }""",
    "strndup": """char *strndup(const char *s, size_t n) {
    char *copy = calloc(n + 1, 1);
    return memcpy(copy, s, n);
}
int main(void) { free(strndup("abc", 2)); return 0; }""",
    "getline": """ssize_t getline(char **line, size_t *n, FILE *in) {
    (void)in;
    *line = malloc(*n = 8);
    return 0;
}
int main(void) { char *p = NULL; size_t n = 0; getline(&p, &n, stdin); free(p); return 0; }""",
    "getdelim": """ssize_t getdelim(char **line, size_t *n, int end, FILE *in) {
    (void)in, (void)end;
    *line = malloc(*n = 8);
    return 0;
}
int main(void) {
    char *p = NULL;
    size_t n = 0;
    getdelim(&p, &n, 'x', stdin);
    free(p);
    return 0;
}""",
    "asprintf": """int asprintf(char **out, const char *fmt, ...) {
    (void)fmt;
    *out = malloc(8);
    return 0;
}
int main(void) { char *p; asprintf(&p, "x"); free(p); return 0; }""",
    "vasprintf": """int vasprintf(char **out, const char *fmt, va_list args) {
    (void)fmt, (void)args;
    *out = malloc(8);
    return 0;
}
static int format(char **out, const char *fmt, ...) {
    va_list args;
    va_start(args, fmt);
    int length = vasprintf(out, fmt, args);
    va_end(args);
    return length;
}
int main(void) { char *p; format(&p, "x"); free(p); return 0; }""",
    "realpath": """char *realpath(const char *path, char *resolved) {
    (void)resolved;
    return strcpy(malloc(8), path);
}
int main(void) { free(realpath("/", NULL)); return 0; }""",
}
PRELUDE = """#define _GNU_SOURCE
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
"""


def _run_source(code: str, settings: Settings) -> Run:
    with session_workspace(settings.workspace_root) as workdir:
        compiled = compile_c(PRELUDE + code, workdir, settings, instrument=True)
        assert compiled.ok, compiled.diagnostics
        assert compiled.instrumented
        return _execute(compiled.binary_path, workdir, settings)


@pytest.mark.parametrize("symbol", sorted(USER_DEFINED))
def test_a_user_defined_ownership_call_links_and_is_tracked(
    settings: Settings, symbol: str
) -> None:
    """The user's version runs, and allocates through the wrapped allocator."""
    run = _run_source(USER_DEFINED[symbol], settings)
    assert run.returncode == 0
    assert run.batch.attached
    assert not run.batch.lost
    (allocated, freed) = run.events
    assert allocated.kind in MALLOC_FAMILY
    assert (freed.kind, freed.arg) == (EventKind.FREE, allocated.result)


def test_libc_asprintf_beside_a_user_vasprintf_still_works(settings: Settings) -> None:
    code = """int vasprintf(char **out, const char *fmt, va_list args) {
    (void)out, (void)fmt, (void)args;
    return -1;
}
int main(void) {
    char *text = NULL;
    if (asprintf(&text, "%d", 42) != 2) return 1;
    puts(text);
    free(text);
    return 0;
}"""
    run = _run_source(code, settings)
    assert (run.returncode, run.stdout) == (0, "42\n")


def test_a_definition_the_preprocessor_drops_leaves_libc_in_place(settings: Settings) -> None:
    code = """#if 0
char *strdup(const char *s) { return NULL; }
#endif
int main(void) { char *p = strdup("abc"); puts(p); free(p); return 0; }"""
    run = _run_source(code, settings)
    assert (run.returncode, run.stdout) == (0, "abc\n")


SIGNAL_SWEEP = """
import gdb

gdb.execute("set disable-randomization off")
gdb.execute("handle SIGUSR1 nostop noprint pass")
gdb.execute("break next_round")
gdb.execute("run")


def step_in_program():
    # One instruction of the program's own; calls into shared libraries run whole.
    gdb.execute("stepi", to_string=True)
    while gdb.solib_name(gdb.newest_frame().pc()) is not None:
        gdb.execute("finish", to_string=True)


depth = 1
swept = False
while not swept:
    gdb.execute("tbreak *&__wrap_malloc", to_string=True)
    gdb.execute("continue", to_string=True)
    caller = gdb.newest_frame().older().pc()
    for _ in range(depth):
        step_in_program()
        if gdb.newest_frame().pc() == caller:
            swept = True
            break
    gdb.execute("signal SIGUSR1", to_string=True)  # runs on to the next round
    depth += 1
print(f"swept {depth}")
gdb.execute("delete")
gdb.execute("continue")
"""


def test_a_signal_inside_a_wrapper_never_leaves_it_marked_in_flight(settings: Settings) -> None:
    """Interrupt ``malloc`` after every one of its instructions, with a handler that
    allocates: a count left behind would make every later stop inconclusive."""
    with session_workspace(settings.workspace_root) as workdir:
        compiled = _compile(workdir, "journal_shim_signal.c", settings, instrument=True)
        path = workdir / JOURNAL_NAME
        create_journal(path, 1 << 16)
        script = workdir / "sweep.py"
        script.write_text(SIGNAL_SWEEP)
        proc = subprocess.run(
            ["gdb", "--nx", "-batch", "-x", str(script), str(compiled.binary_path)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            env={**os.environ, JOURNAL_ENV: str(path), "LD_BIND_NOW": "1"},
            cwd=workdir,
            timeout=90,
            check=False,
        )
        with JournalReader(path) as reader:
            batch = reader.read_new()
    assert "exited normally" in proc.stdout, proc.stdout + proc.stderr
    swept = re.search(r"^swept (\d+)$", proc.stdout, re.MULTILINE)
    assert swept is not None
    assert int(swept.group(1)) > 20  # the whole wrapper, not its first instructions
    assert batch.attached
    assert LostFlag.REENTRANT in batch.lost  # some signals did land inside the wrapper
    assert not batch.in_flight
