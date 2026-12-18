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

_NULL_LITERAL_RE = re.compile(r"(?<![\w.])0[xX]0+[uUlL]*\b")
"""The NULL address as GDB prints it or a program spells it (``0x0``, ``0x00UL``)."""
_CAST_TYPE_RE = re.compile(r"\s*[A-Za-z_][\w\s\[\]*(),]*")
"""What a cast's parentheses may hold: a type name, ``(*)`` declarators included."""
_COMPARISONS = ("==", "!=")


def _cast_before(expr: str, end: int) -> int | None:
    """Start of the pointer cast ``(T *)`` whose ``)`` closes just before ``end`` (opening
    parentheses around the operand skipped), else ``None``."""
    idx = end - 1
    while idx >= 0 and (expr[idx].isspace() or expr[idx] == "("):
        idx -= 1
    if idx < 0 or expr[idx] != ")":
        return None
    depth = 0
    for start in range(idx, -1, -1):
        depth += {")": 1, "(": -1}.get(expr[start], 0)
        if depth == 0:
            body = expr[start + 1 : idx]
            return start if "*" in body and _CAST_TYPE_RE.fullmatch(body) else None
    return None


def dereferences_null_cast(expr: str) -> bool:
    """``expr`` casts the NULL address to a pointer for anything but a comparison.

    ``*(struct Node *) 0x0``, ``((T * const)(0x0))->next`` and ``(*(int (*)[3])0x0)[1]``
    would read the first page; ``(p != (void *)0x0)`` only compares an address, and a
    comparison with a bare ``0x0`` (``p != 0x0``) holds no cast at all.
    """
    for literal in _NULL_LITERAL_RE.finditer(expr):
        start = _cast_before(expr, literal.start())
        if start is None:
            continue
        before = expr[:start].rstrip(" \t(")
        after = expr[literal.end() :].lstrip(" \t)")
        if before.endswith("*") or after.startswith(("->", "[", ".")):
            return True  # a dereference, whatever surrounds it
        if not (before.endswith(_COMPARISONS) or after.startswith(_COMPARISONS)):
            return True  # a bare NULL pointer, typed only to be read through
    return False


_UNREADABLE_MARKERS = ("Cannot access memory", "<optimized out>", "<error:")


class ExpressionEvaluator:
    def __init__(self, session: GdbSession) -> None:
        self.session = session

    def evaluate(self, expr: str) -> str | None:
        return self.evaluate_many([expr]).get(expr)

    def evaluate_many(self, exprs: Iterable[str]) -> dict[str, str | None]:
        ordered = list(dict.fromkeys(exprs))
        results: dict[str, str | None] = dict.fromkeys(ordered)
        safe = [e for e in ordered if e and not dereferences_null_cast(e)]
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
