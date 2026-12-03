"""Batched ``-data-evaluate-expression`` with per-expression error isolation.

Every distinct expression of a batch is sent in one pipe write with its own
token; a GDB ``^error`` on one of them yields ``None`` for that expression only.
Expressions that would dereference a NULL cast are never sent.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable

from tracelab.gdb.errors import TraceAbort
from tracelab.gdb.mi_transport import mi_quote
from tracelab.gdb.mi_values import parse_scalar
from tracelab.gdb.session import GdbSession

logger = logging.getLogger(__name__)

_NULL_DEREF_MARKERS = ("(0x0)", " 0x0)")
_UNREADABLE_MARKERS = ("Cannot access memory", "<optimized out>", "<error:")


class ExpressionEvaluator:
    def __init__(self, session: GdbSession) -> None:
        self.session = session

    def evaluate(self, expr: str) -> str | None:
        return self.evaluate_many([expr]).get(expr)

    def evaluate_many(self, exprs: Iterable[str]) -> dict[str, str | None]:
        ordered = list(dict.fromkeys(exprs))
        results: dict[str, str | None] = dict.fromkeys(ordered)
        safe = [e for e in ordered if e and not any(m in e for m in _NULL_DEREF_MARKERS)]
        if not safe:
            return results
        try:
            replies = self.session.commands(
                [f"-data-evaluate-expression {mi_quote(e)}" for e in safe]
            )
        except TraceAbort:
            raise
        except Exception as exc:  # transport hiccup: degrade to "unknown"
            logger.debug("batch evaluation failed: %s", exc)
            return results
        for expr, reply in zip(safe, replies, strict=True):
            if reply.cls != "done":
                continue
            value = reply.payload.get("value")
            if value is None:
                continue
            text = str(value)
            if any(m in text for m in _UNREADABLE_MARKERS):
                continue
            results[expr] = text
        return results

    def evaluate_int(self, expr: str) -> int | None:
        raw = self.evaluate(expr)
        if raw is None:
            return None
        value = parse_scalar(raw)
        return value if isinstance(value, int) and not isinstance(value, bool) else None
