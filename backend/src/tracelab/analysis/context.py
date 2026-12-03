"""Where execution is stopped, as seen by the syntactic analyzers."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

IntEvaluator = Callable[[str], int | None]
"""Evaluates a side-effect-free C expression in the current frame (``None`` on failure)."""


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
