"""Syntactic value-origin detection: which array slot a scalar was loaded from.

When a function contains ``x = arr[expr];`` (or ``T x = arr[expr];``), the scalar
``x`` holds a copy of an element of ``arr``. The visualizer marks that slot as the
value's source (a quicksort pivot, an insertion-sort key, a running minimum)
without ever relying on what the variable is called.

Resolution is two-step: re-evaluate the subscript and confirm the slot still
holds the value; otherwise accept the slot only if it is the *unique* element
equal to the value (it may have moved during a swap). Ambiguity yields nothing.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache

from tracelab.analysis.c_lexicon import (
    C_SYNTAX_KEYWORDS,
    IDENT,
    INT_LITERAL_RE,
    is_side_effect_free,
)
from tracelab.analysis.context import IntEvaluator
from tracelab.contracts.snapshot import Scalar, ValueOrigin

_LOAD_RE = re.compile(rf"(?<![\w.>\]])({IDENT})\s*=(?!=)\s*({IDENT})\s*\[([^\[\]]+)\]\s*;")


@dataclass(frozen=True, slots=True)
class OriginCandidate:
    array: str
    index_expr: str


@lru_cache(maxsize=512)
def find_origin_candidates(body: str) -> Mapping[str, tuple[OriginCandidate, ...]]:
    """``scalar -> (array, index_expr)`` load sites in ``body``, most recent last."""
    found: dict[str, list[OriginCandidate]] = {}
    for match in _LOAD_RE.finditer(body):
        var, array, index = match.group(1), match.group(2), match.group(3).strip()
        if var == array or var in C_SYNTAX_KEYWORDS or array in C_SYNTAX_KEYWORDS:
            continue
        cand = OriginCandidate(array, index)
        bucket = found.setdefault(var, [])
        if cand not in bucket:
            bucket.append(cand)
    return {var: tuple(cands) for var, cands in found.items()}


def _is_numeric(value: Scalar) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def resolve_value_origins(
    candidates: Mapping[str, Sequence[OriginCandidate]],
    scalars: Mapping[str, Scalar],
    arrays: Mapping[str, Sequence[Scalar]],
    evaluate: IntEvaluator,
) -> dict[str, ValueOrigin]:
    origins: dict[str, ValueOrigin] = {}
    for var, cands in candidates.items():
        value = scalars.get(var)
        if value is None or not _is_numeric(value):
            continue
        visible = [c for c in reversed(cands) if c.array in arrays]
        if not visible:
            continue

        resolved: ValueOrigin | None = None
        for cand in visible:
            elems = arrays[cand.array]
            index = _resolve_index(cand.index_expr, scalars, evaluate)
            if index is not None and 0 <= index < len(elems) and elems[index] == value:
                resolved = ValueOrigin(array=cand.array, index=index)
                break
        if resolved is None:
            for cand in visible:
                hits = [i for i, elem in enumerate(arrays[cand.array]) if elem == value]
                if len(hits) == 1:
                    resolved = ValueOrigin(array=cand.array, index=hits[0])
                    break
        if resolved is not None:
            origins[var] = resolved
    return origins


def _resolve_index(expr: str, scalars: Mapping[str, Scalar], evaluate: IntEvaluator) -> int | None:
    direct = scalars.get(expr)
    if isinstance(direct, int) and not isinstance(direct, bool):
        return direct
    if INT_LITERAL_RE.match(expr):
        return int(expr)
    if is_side_effect_free(expr):
        return evaluate(expr)
    return None
