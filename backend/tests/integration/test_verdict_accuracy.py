"""Verdicts on C shapes that are easy to misread, traced through a real gcc and GDB."""

from __future__ import annotations

import pytest

from tracelab.config import Settings
from tracelab.contracts.protocol import TraceMode
from tracelab.dwarf.type_resolver import UNKNOWN_NESTING, TypeResolver
from tracelab.gdb.evaluator import ExpressionEvaluator
from tracelab.gdb.session import GdbSession
from tracelab.sandbox.compiler import compile_c
from tracelab.sandbox.workspace import session_workspace
from tracelab.trace.engine import TraceEngine

from .conftest import fixture_source
from .heap_trace import HeapTrace, heap_trace

pytestmark = pytest.mark.integration


def _found(run: HeapTrace, kind: str) -> set[tuple[int, str, int | None, int | None]]:
    return {(w.line, w.expression, w.index, w.length) for w in run.warnings(kind)}


def test_pointers_to_arrays_are_judged_by_row_and_column(settings: Settings) -> None:
    run = heap_trace("pointer_to_array.c", settings)
    assert _found(run, "out_of_bounds") == {
        (run.line("seen += m[0][5];"), "m[0][5]", 5, 4),
        (run.line("mat[0][6] = 2;"), "mat[0][6]", 6, 4),
        (run.line("mat[8][0] = 3;"), "mat[8]", 8, 8),
    }
    assert [(w.line, w.expression) for w in run.warnings("use_after_free")] == [
        (run.line("total += mat[1][1];"), "mat[1]")
    ]
    after_free = next(s for s in run.snapshots if s.line == run.line("total += mat[1][1];"))
    hazards = after_free.stack_frames.hazards
    assert {name: hazard.kind for name, hazard in hazards.items()} == dict.fromkeys(
        ("mat", "by_row", "by_name", "raw"), "dangling"
    )


def test_allocations_smaller_than_one_element_are_out_of_bounds(settings: Settings) -> None:
    """A struct's first members may still fit, and a trailing array has no proven length."""
    run = heap_trace("short_allocations.c", settings)
    assert _found(run, "out_of_bounds") == {
        (run.line("three[0] = 1;"), "three[0]", 0, 0),
        (run.line("none[0] = 2;"), "none[0]", 0, 0),
    }


def test_dimensions_of_parenthesised_declarators_are_no_subscripts(settings: Settings) -> None:
    run = heap_trace("parenthesised_declarators.c", settings)
    past_end = run.line("seen += pa[n + 1] != NULL;")
    assert _found(run, "out_of_bounds") == {(past_end, "pa[n + 1]", 3, 3)}


@pytest.mark.parametrize("stdin", ["sort", "tree"])
def test_a_block_kept_by_a_library_callback_never_leaks(settings: Settings, stdin: str) -> None:
    run = heap_trace("library_callbacks.c", settings, stdin=stdin)
    assert run.leaks == []
    assert "inconclusive" in run.verdicts()


def test_a_block_kept_by_a_callback_held_in_a_variable_never_leaks(settings: Settings) -> None:
    run = heap_trace("library_callback_through_pointers.c", settings)
    assert run.leaks == []
    assert "inconclusive" in run.verdicts()


@pytest.mark.parametrize("mode", ["into", "over"])
@pytest.mark.parametrize("spelling", ["", "#define NAMED\n"])
def test_a_block_kept_by_a_callback_held_in_a_global_never_leaks(
    settings: Settings, mode: TraceMode, spelling: str
) -> None:
    source = spelling + fixture_source("library_callback_global.c")
    events = list(TraceEngine(settings).run(source, mode=mode))
    run = HeapTrace(source, events)
    assert run.completed.exit_code == 0
    assert run.leaks == []
    assert "inconclusive" in run.verdicts()


@pytest.mark.parametrize("spelling", ["", "#define NAMED\n"])
def test_a_block_behind_a_pointer_to_an_incomplete_union_never_leaks(
    settings: Settings, spelling: str
) -> None:
    source = spelling + fixture_source("incomplete_unions.c")
    run = HeapTrace(source, list(TraceEngine(settings).run(source)))
    assert run.completed.exit_code == 0
    assert run.leaks == []
    assert "inconclusive" in run.verdicts()


@pytest.mark.parametrize(("spelling", "name"), [("", "union Opaque"), ("#define NAMED\n", "Alias")])
def test_the_layout_of_an_incomplete_union_is_unknown(
    settings: Settings, spelling: str, name: str
) -> None:
    """GDB names such a union or refuses it, by version; neither proves it pointer-free."""
    with session_workspace(settings.workspace_root) as workdir:
        source = spelling + fixture_source("incomplete_unions.c")
        compiled = compile_c(source, workdir, settings)
        with GdbSession(compiled.binary_path, settings) as session:
            session.start()
            types = TypeResolver(lambda spelled: "".join(session.console(f"ptype {spelled}")))
            assert types.pointer_nesting(name) == UNKNOWN_NESTING
            assert types.points_at_pointers(f"{name} *")


def test_unnamed_members_are_shown_and_judged_by_what_they_hold(settings: Settings) -> None:
    run = heap_trace("anonymous_members.c", settings)
    assert run.leaks == []  # ``held.text`` in main owns the block while ``visit`` runs
    visiting = next(s for s in run.snapshots if s.line == run.line("return held + shape->kind;"))
    assert run.heap(visiting).leak_check == "inconclusive"
    shape = next(n for n in visiting.graph.nodes if "Shape" in n.type)
    assert shape.fields == {
        "kind": 1,
        "<anonymous 1>": "{radius = 2, side = 2}",
        "corner": "{{x = 3, y = 0}, {x = 0, y = 4}}",
        "<anonymous 2>": "{red = 5, blue = 6}",
    }
    assert not any("->" in a.name for a in visiting.arrays)


def test_a_pointer_to_array_member_is_no_copy_of_its_struct(settings: Settings) -> None:
    run = heap_trace("array_pointer_member.c", settings)
    cards = [[n.type for n in s.graph.nodes] for s in run.snapshots]
    assert max(shown.count("struct Grid") for shown in cards) == 1
    # The rows have a card only on the step that frees them.
    assert [shown for shown in cards if set(shown) - {"struct Grid"}] == [
        ["heap block", "struct Grid"]
    ]
    assert not any("->" in a.name for s in run.snapshots for a in s.arrays)
    assert _found(run, "out_of_bounds") == {
        (run.line("grid->mat[1][5] = 7;"), "grid->mat[1][5]", 5, 4)
    }
    assert run.leaks == []
    assert run.verdicts() == {"complete"}


def test_pointer_free_unnamed_members_keep_leak_verdicts(settings: Settings) -> None:
    run = heap_trace("anonymous_numbers.c", settings)
    assert [(w.line, w.leak_kind) for w in run.leaks] == [(run.line("lost = NULL;"), "definite")]


def test_the_exit_report_sees_what_the_last_line_stored(settings: Settings) -> None:
    run = heap_trace("exit_last_line.c", settings)
    report = run.exit_report()
    assert (report.still_reachable_blocks, report.lost_blocks) == (3, 0)


def test_blocks_stored_through_unnamed_lvalues_never_leak(settings: Settings) -> None:
    run = heap_trace("hidden_heap_writes.c", settings)
    assert run.leaks == []
    assert run.exit_report().lost_blocks == 0


@pytest.mark.parametrize("mode", ["into", "over"])
def test_judging_a_line_never_runs_the_code_written_on_it(
    settings: Settings, mode: TraceMode
) -> None:
    """The traced program prints what it prints alone: no call runs twice, no step twice."""
    run = heap_trace("side_effect_expressions.c", settings, mode=mode)
    assert run.stdout.splitlines() == ["made 1", "calls 4", "i 2 sum 12"]
    assert run.leaks == []
    assert run.warnings("out_of_bounds") == []


def test_gdb_refuses_to_call_functions_of_the_program(settings: Settings) -> None:
    with session_workspace(settings.workspace_root) as workdir:
        source = fixture_source("side_effect_expressions.c")
        compiled = compile_c(source, workdir, settings)
        with GdbSession(compiled.binary_path, settings) as session:
            session.start()
            evaluator = ExpressionEvaluator(session)
            assert evaluator.evaluate_many(["next()", "calls"]) == {"next()": None, "calls": "0"}


@pytest.mark.parametrize("mode", ["into", "over"])
def test_a_block_kept_by_a_function_called_through_a_pointer_never_leaks(
    settings: Settings, mode: TraceMode
) -> None:
    run = heap_trace("indirect_retention.c", settings, mode=mode)
    assert run.leaks == []
    assert ("inconclusive" in run.verdicts()) == (mode == "over")  # ``into`` sees every call


def test_guarded_accesses_are_reported_only_when_they_run(settings: Settings) -> None:
    run = heap_trace("guarded_accesses.c", settings)
    assert _found(run, "out_of_bounds") == {
        (run.line("if (i <= 4 && a[i] > 100000)"), "a[i]", 4, 4),
        (run.line("int late = (i <= 4) ? a[i]"), "a[i]", 4, 4),
        (run.line("if (i < 4 ||") + 1, "a[i]", 4, 4),
    }
    assert [(w.line, w.expression) for w in run.warnings("use_after_free")] == [
        (run.line("if (cell != NULL && cell->val"), "cell->val")
    ]
    tainted = {name for s in run.snapshots for name in s.stack_frames.hazards}
    assert tainted == {"late", "cell"}  # ``x`` never received a value from past the array


def test_the_step_of_a_for_loop_is_judged_only_after_its_body(settings: Settings) -> None:
    run = heap_trace("loop_steps.c", settings)
    assert run.completed.exit_code == 0
    assert {(w.line, w.expression) for w in run.warnings("use_after_free")} == {
        (run.line("for (p = lost;"), "p->next")
    }


def test_accesses_are_judged_by_the_values_they_really_go_through(settings: Settings) -> None:
    """Rebound pointers, a false ternary's middle and a chained store: one real access."""
    run = heap_trace("same_line_rebinding.c", settings)
    assert run.completed.exit_code == 0
    assert run.warnings("out_of_bounds") == []
    assert [(w.line, w.expression, w.access) for w in run.warnings("use_after_free")] == [
        (run.line("a = slot[3] = 5;"), "slot[3]", "write")
    ]
    tainted = {
        name
        for s in run.snapshots
        for name, hazard in s.stack_frames.hazards.items()
        if hazard.kind != "dangling"
    }
    assert tainted == set()


def test_a_thread_started_before_main_hides_roots_from_the_first_step(
    settings: Settings,
) -> None:
    run = heap_trace("constructor_thread.c", settings)
    assert run.completed.exit_code == 0
    assert run.leaks == []
    assert run.heap(run.snapshots[0]).leak_check == "inconclusive"
