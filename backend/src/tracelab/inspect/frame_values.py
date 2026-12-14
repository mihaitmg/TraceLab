"""Values of C expressions at a stop, preferring what the frame already collected."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from tracelab.analysis.c_lexicon import is_side_effect_free
from tracelab.analysis.c_source import CSourceIndex
from tracelab.analysis.evaluation_guards import Condition, is_checkable
from tracelab.analysis.memory_access import MemoryAccess
from tracelab.gdb.frames import FrameVar
from tracelab.inspect.context import Inspectors


def known_values(
    ins: Inspectors, exprs: Sequence[str], leaf: Mapping[str, FrameVar]
) -> dict[str, str | None]:
    """Values of ``exprs``: from the frame's variables when collected, else from GDB.

    The expressions come from the traced source, and GDB evaluates them in the live program:
    one with side effects (``tab[i++]``, ``tab[next()]``) is never sent and has no value.
    """
    values: dict[str, str | None] = {}
    missing: list[str] = []
    for expr in exprs:
        var = leaf.get(expr)
        if var is not None and var.value is not None:
            values[expr] = var.value
        elif is_side_effect_free(expr):
            missing.append(expr)
        else:
            values[expr] = None
    if missing:
        values.update(ins.evaluator.evaluate_many(missing))
    return values


def conditions_hold(
    ins: Inspectors, conditions: Sequence[Condition], assigned: frozenset[str]
) -> bool:
    """Every condition is proven at this stop, before the line runs. One that cannot be
    evaluated safely, or that the line's own assignments may change, is not."""
    if not all(is_checkable(condition, assigned) for condition in conditions):
        return False
    tests = [f"({condition.text}) != 0" for condition in conditions]
    values = ins.evaluator.evaluate_many(dict.fromkeys(tests)) if tests else {}
    return all(
        values.get(test) == ("1" if condition.holds else "0")
        for test, condition in zip(tests, conditions, strict=True)
    )


def reads_current_values(
    source: CSourceIndex,
    access: MemoryAccess,
    line: int,
    *,
    came_from: int | None,
    assigned: frozenset[str],
) -> bool:
    """An access in a ``for`` header goes through the values seen before ``line`` runs.

    The step runs only once the body did (``came_from`` is the line the frame was on
    before), and the test runs after the start or the step, whose assignments it reads.
    """
    if access.clause == "test":
        return access.root not in assigned
    if access.clause == "step":
        return came_from is not None and came_from in source.loop_body_lines(line)
    return True
