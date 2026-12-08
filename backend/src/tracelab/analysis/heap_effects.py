"""Pure per-line facts about heap effects the trace cannot see coming.

The heap ledger stays exact only while every ``free`` and ``realloc`` of the
program is observed. These helpers recognise source lines that may run
allocator calls out of sight, so the ledger can stop claiming exactness, and
lines that may write heap memory, so cached raw block contents are dropped.
"""

from __future__ import annotations

import re
from functools import lru_cache

from tracelab.analysis.c_lexicon import C_CONTROL_KEYWORDS, C_SYNTAX_KEYWORDS, CALL_SITE_RE, IDENT
from tracelab.analysis.memory_access import analyze_line
from tracelab.contracts.protocol import TraceMode

READ_ONLY_LIBC = frozenset(
    {"printf", "puts", "putchar", "fprintf", "strlen", "strcmp", "strncmp", "memcmp", "abs", "labs"}
)
"""libc calls that never write user memory (``c_lexicon`` lists no ``<math.h>`` function)."""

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


@lru_cache(maxsize=4096)
def may_mutate_heap(line_text: str, user_functions: frozenset[str], mode: TraceMode) -> bool:
    """True when running ``line_text`` may change the contents of a heap block.

    Writes through ``->``, ``*`` or ``[]``, allocations and ``free`` do; so does any
    call the trace does not step through: a user function in ``over`` mode, a call
    through an expression, or a function other than a read-only libc one.
    """
    effects = analyze_line(line_text)
    if effects.allocations or any(a.mode == "write" for a in effects.accesses):
        return True
    if calls_through_expression(line_text):
        return True
    for match in CALL_SITE_RE.finditer(line_text):
        name = match.group(1)
        if name in C_CONTROL_KEYWORDS or name in C_SYNTAX_KEYWORDS or name in READ_ONLY_LIBC:
            continue
        if mode == "into" and name in user_functions:
            continue
        return True
    return False
