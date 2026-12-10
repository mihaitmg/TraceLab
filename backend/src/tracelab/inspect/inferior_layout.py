"""Word size and data region of the traced program, from linker symbols.

The leak detector scans the program's globals and function-scope statics for
words that still reference heap blocks. Both live in ``[&__data_start, &_end)``:
``.data`` then ``.bss``, bounded by symbols the toolchain defines on every target.
The pointer width comes from ``sizeof(void *)``, so nothing assumes an ISA.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from tracelab.gdb.mi_values import parse_scalar
from tracelab.inspect.context import Evaluator

WORD_SIZE_EXPR = "sizeof(void *)"
DATA_START_EXPR = "(unsigned long)&__data_start"
DATA_END_EXPR = "(unsigned long)&_end"
LAYOUT_EXPRS = (WORD_SIZE_EXPR, DATA_START_EXPR, DATA_END_EXPR)
_WORD_SIZES = frozenset({4, 8})


@dataclass(frozen=True, slots=True)
class InferiorLayout:
    word_size: int
    """Bytes per pointer."""
    data_start: int
    """First byte of ``.data``."""
    data_end: int
    """One past the last byte of ``.bss``."""


def scalar_int(raw: str | None) -> int | None:
    """An integer answer of ``-data-evaluate-expression`` (``None``: missing or not an int)."""
    if raw is None:
        return None
    value = parse_scalar(raw)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def probe_layout(evaluator: Evaluator) -> InferiorLayout | None:
    """One batched read of the three facts; ``None`` when any is missing or implausible."""
    return layout_from(evaluator.evaluate_many(LAYOUT_EXPRS))


def layout_from(values: Mapping[str, str | None]) -> InferiorLayout | None:
    """The layout from answers to :data:`LAYOUT_EXPRS` (sent within a larger batch)."""
    word_size = scalar_int(values.get(WORD_SIZE_EXPR))
    data_start = scalar_int(values.get(DATA_START_EXPR))
    data_end = scalar_int(values.get(DATA_END_EXPR))
    if word_size is None or data_start is None or data_end is None:
        return None
    if word_size not in _WORD_SIZES or data_end <= data_start:
        return None
    return InferiorLayout(word_size=word_size, data_start=data_start, data_end=data_end)
