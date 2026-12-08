"""Pure per-line facts about heap effects the trace cannot see coming.

The heap ledger stays exact only while every ``free`` and ``realloc`` of the
program is observed. These helpers recognise source lines that may run
allocator calls out of sight, so the ledger can stop claiming exactness.
"""

from __future__ import annotations

import re

from tracelab.analysis.c_lexicon import IDENT

_PAREN_CALLEE_RE = re.compile(r"\(([^()]*)\)\s*\(")
_SUBSCRIPT_CALLEE_RE = re.compile(r"\]\s*\(")
_MEMBER_CALLEE_RE = re.compile(rf"(?:->|\.)\s*{IDENT}\s*\(")
_TYPE_WORDS = frozenset(
    {
        "char", "short", "int", "long", "float", "double", "void", "signed", "unsigned",
        "const", "volatile", "struct", "union", "enum", "size_t", "ssize_t", "_Bool",
    }
)  # fmt: skip
_CAST_RE = re.compile(rf"^(?:{IDENT}\s+)*{IDENT}\s*\**$")


def _is_cast(inside: str) -> bool:
    """``(int)(x)`` / ``(char *)(p)``: a parenthesised type, not a callee."""
    inside = inside.strip()
    if not inside or not _CAST_RE.match(inside):
        return False
    words = re.findall(IDENT, inside)
    return inside.endswith("*") or any(w in _TYPE_WORDS for w in words)


def calls_through_expression(line_text: str) -> bool:
    """True when a call's callee is an expression: ``(*fp)(p)``, ``ops[i](x)``, ``s->fn(x)``.

    Where such a call lands cannot be known from the source, so it may free anything.
    """
    for match in _PAREN_CALLEE_RE.finditer(line_text):
        if not _is_cast(match.group(1)):
            return True
    return bool(_SUBSCRIPT_CALLEE_RE.search(line_text) or _MEMBER_CALLEE_RE.search(line_text))


def count_calls(line_text: str, function: str) -> int:
    """How many times ``function`` is called by name on the line."""
    return len(re.findall(rf"\b{re.escape(function)}\s*\(", line_text))
