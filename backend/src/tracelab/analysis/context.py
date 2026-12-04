"""Where execution is stopped, as seen by the syntactic analyzers."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass

IntEvaluator = Callable[[str], int | None]
"""Evaluates a side-effect-free C expression in the current frame (``None`` on failure)."""

_WORD_RE = re.compile(r"\b[a-zA-Z_][a-zA-Z0-9_]*\b")


def bind_to_scalars(evaluate: IntEvaluator, scalars: Mapping[str, int]) -> IntEvaluator:
    """Evaluate expressions over another frame's integer locals.

    The debugger can only evaluate names in the selected frame (always the leaf), so
    every identifier is replaced by that frame's value first and only constant
    arithmetic is sent: ``i - 1`` with ``i == 3`` becomes ``(3) - 1``. An expression
    naming anything else (a macro, a global, a type, a call) is not evaluated.
    """

    def bound(expr: str) -> int | None:
        if any(word not in scalars for word in _WORD_RE.findall(expr)):
            return None
        return evaluate(_WORD_RE.sub(lambda m: f"({scalars[m.group(0)]})", expr))

    return bound


@dataclass(frozen=True, slots=True)
class StopContext:
    func: str
    line: int
    call_stack: tuple[str, ...]
    """Outermost-first function names; ``call_stack[-1] == func``."""

    @property
    def depth(self) -> int:
        return max(0, len(self.call_stack) - 1)

    @property
    def callers(self) -> tuple[str, ...]:
        """Caller functions, innermost first."""
        return tuple(reversed(self.call_stack[:-1]))
