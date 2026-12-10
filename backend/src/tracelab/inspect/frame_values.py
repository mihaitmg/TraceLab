"""Values of C expressions at a stop, preferring what the frame already collected."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from tracelab.gdb.frames import FrameVar
from tracelab.inspect.context import Inspectors


def known_values(
    ins: Inspectors, exprs: Sequence[str], leaf: Mapping[str, FrameVar]
) -> dict[str, str | None]:
    """Values of ``exprs``: from the frame's variables when collected, else from GDB."""
    values: dict[str, str | None] = {}
    missing: list[str] = []
    for expr in exprs:
        var = leaf.get(expr)
        if var is not None and var.value is not None:
            values[expr] = var.value
        else:
            missing.append(expr)
    if missing:
        values.update(ins.evaluator.evaluate_many(missing))
    return values
