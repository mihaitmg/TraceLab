"""Values of C expressions at a stop, preferring what the frame already collected."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from tracelab.analysis.c_lexicon import is_side_effect_free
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
