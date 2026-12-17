"""Batched ``-data-evaluate-expression`` and ``-data-read-memory-bytes`` with
per-command error isolation.

Every distinct expression (or memory range) of a batch is sent in one pipe write
with its own token; a GDB ``^error`` on one of them yields ``None`` for that
expression or range only. Expressions that would dereference a NULL cast, and
ranges starting in the first page, are never sent.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Sequence
from typing import Any

from tracelab.gdb.errors import TraceAbort
from tracelab.gdb.mi_transport import mi_quote
from tracelab.gdb.mi_values import parse_scalar
from tracelab.gdb.session import GdbSession
from tracelab.heap.address_space import LOW_ADDRESS_GUARD

logger = logging.getLogger(__name__)

_NULL_CAST_RE = re.compile(r"\(\s*[A-Za-z_][\w\s\[\]*]*\*\s*\)\s*\(?\s*0x0\b")
"""A pointer cast of the NULL address (``(struct Node *) 0x0``, ``(int[3]*)(0x0)``), as
built from a pointer value; a comparison with ``0x0`` (``p != 0x0``) is no such cast."""
_UNREADABLE_MARKERS = ("Cannot access memory", "<optimized out>", "<error:")


class ExpressionEvaluator:
    def __init__(self, session: GdbSession) -> None:
        self.session = session

    def evaluate(self, expr: str) -> str | None:
        return self.evaluate_many([expr]).get(expr)

    def evaluate_many(self, exprs: Iterable[str]) -> dict[str, str | None]:
        ordered = list(dict.fromkeys(exprs))
        results: dict[str, str | None] = dict.fromkeys(ordered)
        safe = [e for e in ordered if e and not _NULL_CAST_RE.search(e)]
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

    def read_memory_many(
        self, ranges: Sequence[tuple[int, int]]
    ) -> dict[tuple[int, int], bytes | None]:
        """Raw bytes of each ``(start, length)`` range, in one batch.

        A range is ``None`` when GDB answers ``^error`` or reads only part of it.
        """
        ordered = list(dict.fromkeys(ranges))
        results: dict[tuple[int, int], bytes | None] = dict.fromkeys(ordered)
        safe = [(start, n) for start, n in ordered if start >= LOW_ADDRESS_GUARD and n > 0]
        if not safe:
            return results
        replies = self.session.commands(
            [f"-data-read-memory-bytes {start:#x} {n}" for start, n in safe]
        )
        for (start, n), reply in zip(safe, replies, strict=True):
            if reply.cls == "done":
                results[(start, n)] = _memory_contents(reply.payload.get("memory"), start, n)
        return results


def _memory_contents(chunks: Any, start: int, length: int) -> bytes | None:
    """Join the ``memory`` blocks of one reply; ``None`` unless they cover the range exactly."""
    if not isinstance(chunks, list):
        return None
    try:
        blocks = sorted((int(c["begin"], 16), bytes.fromhex(c["contents"])) for c in chunks)
    except (KeyError, TypeError, ValueError):
        logger.debug("malformed memory reply for %#x+%d: %r", start, length, chunks)
        return None
    data = bytearray()
    for begin, contents in blocks:
        if begin != start + len(data):
            return None
        data += contents
    return bytes(data) if len(data) == length else None
