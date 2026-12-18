from __future__ import annotations

import math
import os
import signal
import threading
import time
from pathlib import Path

import pytest

from tracelab.config import Settings
from tracelab.dwarf.symbols import DwarfSymbolLines
from tracelab.gdb.errors import StepBudgetExceeded, TraceCancelled, TraceTimeout
from tracelab.gdb.evaluator import ExpressionEvaluator
from tracelab.gdb.mi_transport import MiTransport
from tracelab.gdb.session import GdbSession
from tracelab.sandbox.compiler import compile_c
from tracelab.sandbox.workspace import session_workspace

from .conftest import assert_no_leftover_processes, fixture_source, run_trace
from .heap_trace import line_of

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("no_leftovers")]


def test_into_mode_steps_through_user_functions(settings: Settings) -> None:
    run = run_trace(fixture_source("calls.c"), settings, mode="into")
    assert run.error is None
    funcs = [func for func, _ in run.steps]
    assert run.steps[0] == ("main", 16)
    assert ("square", 5) in run.steps
    assert funcs.count("fact") >= 6  # three activations, recursion unrolled
    assert run.steps[-1] == ("main", 23)
    # Never stops inside libc (malloc/printf/free) or system headers.
    assert set(funcs) == {"main", "square", "fact"}
    assert run.termination is not None
    assert run.termination.exited
    assert run.termination.exit_code == 0
    assert_no_leftover_processes(run)


def test_into_mode_enters_calls_left_on_the_line_after_a_return(settings: Settings) -> None:
    # ``cache_head(make_node(3))``: once ``make_node`` returns mid-line, ``cache_head``
    # is still stepped into, and no stop is reported mid-way through the caller line.
    code = fixture_source("leak_patterns.c")
    line = {text.strip(): n for n, text in enumerate(code.splitlines(), start=1)}
    run = run_trace(code, settings, mode="into")
    assert run.error is None
    call = run.steps.index(("main", line["cache_head(make_node(3));"]))
    window = [func for func, _ in run.steps[call : call + 11]]
    assert window == ["main"] + ["make_node"] * 5 + ["cache_head"] * 4 + ["main"]
    assert run.steps[call + 10] == ("main", line["make_node(4);"])
    # ``make_link(2, make_link(3, NULL))`` enters the outer call after the inner one.
    run = run_trace(fixture_source("memcheck_categories.c"), settings, mode="into")
    assert [func for func, _ in run.steps].count("make_link") == 15
    assert run.termination is not None
    assert run.termination.exit_code == 0


def test_an_underscore_named_function_is_a_user_frame(settings: Settings) -> None:
    # ``show(_twice(3))``: ``_twice`` is on the call stack, and returning from it
    # mid-line still steps into ``show`` (the depth counts the ``_``-named frame).
    code = fixture_source("underscore_helper.c")
    line = {text.strip(): n for n, text in enumerate(code.splitlines(), start=1)}
    run = run_trace(code, settings, mode="into")
    assert run.error is None
    inside = run.steps.index(("_twice", line["int doubled = x * 2;"]))
    assert run.frames[inside].call_stack == ("main", "_twice")
    # ``doubled`` and main's ``r`` are both still being declared on their lines.
    assert {v.name: v.owner_func for v in run.frames[inside].variables} == {"x": "_twice"}
    assert ("show", line['printf("v=%d\\n", v);']) in run.steps[inside:]
    assert run.termination is not None
    assert run.termination.exit_code == 0


def test_over_mode_treats_calls_as_one_step(settings: Settings) -> None:
    run = run_trace(fixture_source("calls.c"), settings, mode="over")
    assert run.error is None
    assert run.steps == [("main", line) for line in range(16, 24)]
    assert run.output == "square=16\nfact=6\n"


def test_call_stack_and_caller_variables(settings: Settings) -> None:
    run = run_trace(fixture_source("calls.c"), settings)
    idx = run.steps.index(("square", 6))
    frame = run.frames[idx]
    assert frame.call_stack == ("main", "square")
    by_name = {v.name: v for v in frame.variables}
    assert by_name["v"].frame_level == 0
    assert by_name["v"].value == "4"  # square(*box) with *box == 4
    assert by_name["box"].frame_level == 1
    assert by_name["box"].owner_func == "main"

    deepest = max(run.frames, key=lambda f: len(f.call_stack))
    assert deepest.call_stack == ("main", "fact", "fact", "fact")


def test_scope_filter_hides_uninitialized_declarations(settings: Settings) -> None:
    run = run_trace(fixture_source("stdin_scanf.c"), settings, stdin="3 4 5\n")
    names_at = {
        line: {v.name for v in f.variables}
        for (_, line), f in zip(run.steps, run.frames, strict=True)
    }
    assert names_at[4] == set()  # `int count = 0, total = 0, value;` not executed yet
    assert names_at[6] == {"count", "total", "value"}
    first_five = run.frames[run.steps.index(("main", 5))]
    assert {v.name for v in first_five.variables} == {"count", "total"}


def test_stdin_redirect_and_program_output(settings: Settings) -> None:
    run = run_trace(fixture_source("stdin_scanf.c"), settings, stdin="3 4 5\n")
    assert run.error is None
    assert run.output == "count=3 total=12"
    assert run.lines.count(6) == 3


def test_missing_stdin_reads_eof_instead_of_blocking(settings: Settings) -> None:
    run = run_trace(fixture_source("stdin_scanf.c"), settings)
    assert run.error is None
    assert run.output == "count=0 total=0"


def test_segfault_terminates_with_signal(settings: Settings) -> None:
    run = run_trace(fixture_source("segfault.c"), settings)
    assert run.error is None
    assert run.steps[-1] == ("main", 11)
    term = run.termination
    assert term is not None
    assert term.crashed
    assert term.signal_name == "SIGSEGV"
    assert term.location is not None
    assert term.location.line == 11
    assert_no_leftover_processes(run)


def test_single_line_infinite_loop_hits_inactivity_timeout(tmp_path: Path) -> None:
    code = "int main(void) {\n    unsigned long n = 0;\n    for (;;) n++;\n}\n"
    settings = Settings(workspace_root=tmp_path, step_inactivity_timeout_sec=0.5)
    run = run_trace(code, settings)
    assert isinstance(run.error, TraceTimeout)
    assert_no_leftover_processes(run)


def test_inferior_orphaned_by_a_killed_gdb_is_reaped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """GDB dying abruptly mid-step (a slow CI runner escalating to SIGKILL) orphans the
    killed inferior: it must be reaped, not left as a zombie under the test process."""
    close = MiTransport.close

    def close_after_gdb_dies(transport: MiTransport) -> None:
        assert transport.pid is not None
        os.kill(transport.pid, signal.SIGKILL)
        close(transport)

    monkeypatch.setattr(MiTransport, "close", close_after_gdb_dies)
    code = "int main(void) {\n    unsigned long n = 0;\n    for (;;) n++;\n}\n"
    run = run_trace(code, Settings(workspace_root=tmp_path, step_inactivity_timeout_sec=0.5))
    assert isinstance(run.error, TraceTimeout)
    assert run.inferior_pid is not None
    assert_no_leftover_processes(run)
    assert not Path(f"/proc/{run.inferior_pid}").exists(), "the inferior was never reaped"


def test_step_over_infinite_call_hits_inactivity_timeout(tmp_path: Path) -> None:
    settings = Settings(
        workspace_root=tmp_path, step_inactivity_timeout_sec=0.5, session_timeout_sec=20
    )
    started = time.monotonic()
    run = run_trace(fixture_source("spin.c"), settings, mode="over")
    assert isinstance(run.error, TraceTimeout)
    assert time.monotonic() - started < 5
    assert_no_leftover_processes(run)


def test_session_timeout_and_step_budget(tmp_path: Path) -> None:
    # A loop body spanning two lines: every -exec-next lands on a new line.
    code = (
        "int main(void) {\n    unsigned long n = 0;\n"
        "    for (;;) {\n        n++;\n        n--;\n    }\n}\n"
    )
    timed = run_trace(code, Settings(workspace_root=tmp_path, session_timeout_sec=0.5))
    assert isinstance(timed.error, TraceTimeout)
    assert_no_leftover_processes(timed)

    budget = run_trace(code, Settings(workspace_root=tmp_path, max_steps=25))
    assert isinstance(budget.error, StepBudgetExceeded)
    assert len(budget.steps) == 26  # the initial stop plus 25 steps
    assert_no_leftover_processes(budget)


def test_cancellation_mid_trace(settings: Settings) -> None:
    cancel = threading.Event()
    run = run_trace(fixture_source("calls.c"), settings, cancel_event=cancel, cancel_after_steps=3)
    assert isinstance(run.error, TraceCancelled)
    assert len(run.steps) == 3
    assert_no_leftover_processes(run)


def test_inferior_rlimits_and_dwarf_symbols(settings: Settings) -> None:
    code = fixture_source("calls.c")
    with session_workspace(settings.workspace_root) as workdir:
        compiled = compile_c(code, workdir, settings)
        assert compiled.ok
        with GdbSession(compiled.binary_path, settings) as session:
            stop = session.start()
            assert stop.location is not None
            assert stop.location.func == "main"
            pid = session.inferior_pid
            assert pid is not None
            limits = Path(f"/proc/{pid}/limits").read_text()
            as_line = next(ln for ln in limits.splitlines() if ln.startswith("Max address space"))
            assert str(settings.inferior_address_space_bytes) in as_line
            core_line = next(ln for ln in limits.splitlines() if ln.startswith("Max core"))
            assert core_line.split()[4] == "0"

            symbols = DwarfSymbolLines(session)("main")
            assert symbols["box"] == (16, False)
            assert symbols["f"] == (19, False)
            with pytest.raises(LookupError):
                DwarfSymbolLines(session)("square")

            evaluator = ExpressionEvaluator(session)
            values = evaluator.evaluate_many(["sizeof(int)", "no_such_var", "1 +", "*(int *)0x0"])
            assert values == {
                "sizeof(int)": "4",
                "no_such_var": None,
                "1 +": None,
                "*(int *)0x0": None,
            }
            assert evaluator.evaluate_int("6 * 7") == 42
        gdb_pid = session.transport.pid
    assert gdb_pid is not None
    assert not Path(f"/proc/{gdb_pid}").exists()


def test_compile_errors_are_reported_without_paths(settings: Settings) -> None:
    with session_workspace(settings.workspace_root) as workdir:
        result = compile_c("int main(void) { return missing; }\n", workdir, settings)
    assert not result.ok
    assert "target.c:1:" in result.diagnostics
    assert str(workdir) not in result.diagnostics
    assert not workdir.exists()


def test_math_library_calls_link_and_trace(settings: Settings) -> None:
    run = run_trace(fixture_source("libm_calls.c"), settings)
    assert run.error is None
    assert run.output == "total=12.3881\n"
    # sqrt/atan2/pow run as single steps: the trace never stops inside libm.
    assert {func for func, _ in run.steps} == {"main", "polar_angle"}

    frame = run.frames[run.steps.index(("polar_angle", 6))]
    by_name = {v.name: v for v in frame.variables}
    assert by_name["x"].value is not None
    assert by_name["angle"].value is not None
    assert math.isclose(float(by_name["x"].value), 1.0)
    assert math.isclose(float(by_name["angle"].value), math.atan2(1.0, 1.0))

    assert run.termination is not None
    assert run.termination.exited
    assert run.termination.exit_code == 0
    assert_no_leftover_processes(run)


def test_long_recursive_trace_is_fast(settings: Settings) -> None:
    code = (
        "int depth(int n) {\n"
        "    if (n == 0)\n"
        "        return 0;\n"
        "    int below = depth(n - 1);\n"
        "    return below + 1;\n"
        "}\n"
        "int main(void) {\n"
        "    int total = 0;\n"
        "    for (int k = 0; k < 50; k++)\n"
        "        total += depth(10);\n"
        "    return total == 500 ? 0 : 1;\n"
        "}\n"
    )
    started = time.monotonic()
    run = run_trace(code, settings)
    elapsed = time.monotonic() - started
    assert run.error is None, run.error
    assert len(run.steps) > 2000
    assert run.termination is not None
    assert run.termination.exit_code == 0
    assert elapsed < 20, f"{len(run.steps)} steps took {elapsed:.1f}s"


INDIRECT_USER_CALLS = {
    "sum += (*hook)(1);": ["twice"],
    "sum += hook(2);": ["twice"],
    "sum += table[1](3);": ["twice"],
    "sum += (*ops->run)(4);": ["twice"],
    "sum += (ops->run)(5);": ["twice"],
    "sum += pick()(6);": ["pick", "twice"],
    "ops->free(&values[0]);": ["wipe"],
}


def test_calls_through_pointers_are_stepped_into(settings: Settings) -> None:
    source = fixture_source("indirect_calls.c")
    run = run_trace(source, settings)
    entered: dict[int, list[str]] = {}
    line = 0
    for func, at in run.steps:
        if func == "main":
            line = at
        elif func not in entered.setdefault(line, []):
            entered[line].append(func)
    # Library functions reached through a pointer, and what they call back, leave no stop.
    assert entered == {line_of(source, text): funcs for text, funcs in INDIRECT_USER_CALLS.items()}
    assert run.lines[-1] == line_of(source, "printf(") + 2
    assert run.output.splitlines() == ["out", *["loop"] * 40, "42 0 2"]


def test_calls_through_pointers_are_one_step_in_over_mode(settings: Settings) -> None:
    run = run_trace(fixture_source("indirect_calls.c"), settings, mode="over")
    assert {func for func, _ in run.steps} == {"main"}
