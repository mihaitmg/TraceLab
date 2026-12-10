"""Pure per-line facts about heap effects the trace cannot see coming.

The heap ledger stays exact only while every ``free`` and ``realloc`` of the
program is observed. These helpers recognise source lines that may run
allocator calls out of sight, so the ledger can stop claiming exactness, and
lines that may write heap memory, so cached raw block contents are dropped.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache

from tracelab.analysis.c_lexicon import (
    C_CONTROL_KEYWORDS,
    C_SYNTAX_KEYWORDS,
    CALL_SITE_RE,
    IDENT,
    LOOP_KEYWORD_RE,
)
from tracelab.analysis.memory_access import analyze_line
from tracelab.contracts.protocol import TraceMode

READ_ONLY_LIBC = frozenset(
    {"printf", "puts", "putchar", "fprintf", "strlen", "strcmp", "strncmp", "memcmp", "abs", "labs"}
)
"""libc calls that never write user memory (``c_lexicon`` lists no ``<math.h>`` function)."""

ALLOCATOR_CALLS = frozenset({"malloc", "calloc", "realloc", "reallocarray", "free"})
RELEASING_CALLS = frozenset({"free", "realloc", "reallocarray"})
"""libc calls that release or move a block they are given."""
NEVER_RELEASES = READ_ONLY_LIBC | frozenset(
    {
        "malloc", "calloc", "memcpy", "memmove", "memset", "strcpy", "strncpy", "strcat",
        "strncat", "sprintf", "snprintf", "strchr", "strrchr", "strstr", "atoi", "atol",
        "scanf", "sscanf", "fscanf", "strtol", "strtoul", "strtoll", "strtoull", "strtod",
        "strtof", "fgets", "fread", "fwrite", "time", "gettimeofday", "isalpha", "isdigit",
        "isspace", "isalnum", "isupper", "islower", "toupper", "tolower",
    }
)  # fmt: skip
"""libc calls that never free or reallocate memory they are handed (directly or via ``&p``)."""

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


def repeats_heap_calls(line_text: str) -> bool:
    """A loop on one line around allocator calls: ``for (...) free(rows[i]);``.

    The trace sees the line once, but its ``free`` / ``malloc`` calls run an unknown
    number of times, so their arguments and results cannot be captured.
    """
    if not LOOP_KEYWORD_RE.search(line_text):
        return False
    return any(m.group(1) in ALLOCATOR_CALLS for m in CALL_SITE_RE.finditer(line_text))


def enclosing_callee(line_text: str, pos: int) -> str | None:
    """Name of the call whose argument list holds position ``pos``.

    ``None`` outside any call; ``""`` for a call through an expression (``(*fp)(x)``).
    Grouping parentheses, casts and ``if`` / ``while`` conditions are looked through.
    """
    depth = 0
    for i in range(pos - 1, -1, -1):
        char = line_text[i]
        if char == ")":
            depth += 1
        elif char == "(":
            if depth:
                depth -= 1
                continue
            before = line_text[:i].rstrip()
            if before.endswith((")", "]")):
                return ""
            match = re.search(rf"({IDENT})$", before)
            if match is None:
                continue
            name = match.group(1)
            if name in C_CONTROL_KEYWORDS or name in C_SYNTAX_KEYWORDS:
                continue
            return name
    return None


@dataclass(frozen=True, slots=True)
class HandedValue:
    """An identifier passed into a call the trace does not step through."""

    callee: str
    """The receiving call (``""``: a call through an expression)."""
    name: str
    address_of: bool
    """Passed as ``&name`` (the callee may store a new pointer into it)."""


_UNARY_CONTEXT = frozenset("(,=!?:;{")


def handed_to_untraced_calls(line_text: str, user_functions: frozenset[str]) -> list[HandedValue]:
    """Bare identifiers (not themselves called) in the arguments of non-user calls.

    ``tdestroy(root, release)`` hands ``root`` and ``release``; ``getline(&line, &cap, f)``
    hands ``&line``, ``&cap`` and ``f``. Calls into user functions are stepped through
    and handed nothing here.
    """
    handed: list[HandedValue] = []
    for match in re.finditer(IDENT, line_text):
        name, start, end = match.group(0), match.start(), match.end()
        if name in C_SYNTAX_KEYWORDS or name in C_CONTROL_KEYWORDS:
            continue
        if line_text[end:].lstrip().startswith("("):
            continue  # a call, not a value
        prefix = line_text[:start].rstrip()
        if prefix.endswith((".", "->")):
            continue  # a member name
        callee = enclosing_callee(line_text, start)
        if callee is None or callee in user_functions:
            continue
        address_of = prefix.endswith("&") and not prefix.endswith("&&")
        if address_of:
            operand = prefix[:-1].rstrip()
            address_of = not operand or operand[-1] in _UNARY_CONTEXT
        handed.append(HandedValue(callee, name, address_of))
    return handed


def releasing_functions(bodies: Mapping[str, str]) -> frozenset[str]:
    """User functions whose body may free or move a block, directly or through calls.

    A body releases when it calls (or names as a value) ``free`` / ``realloc``, calls
    through an expression, calls a library function outside :data:`NEVER_RELEASES`, or
    names a user function that releases. Comparators that only read stay out, so a
    ``qsort`` callback keeps the ledger exact.
    """
    users = frozenset(bodies)
    names = {f: set(re.findall(IDENT, body)) for f, body in bodies.items()}
    releasing: set[str] = set()
    for function, body in bodies.items():
        if names[function] & RELEASING_CALLS or calls_through_expression(body):
            releasing.add(function)
            continue
        for match in CALL_SITE_RE.finditer(body):
            callee = match.group(1)
            if callee in users or callee in C_CONTROL_KEYWORDS or callee in C_SYNTAX_KEYWORDS:
                continue
            if callee not in NEVER_RELEASES:
                releasing.add(function)
                break
    changed = True
    while changed:
        changed = False
        for function in users - releasing:
            if names[function] & releasing:
                releasing.add(function)
                changed = True
    return frozenset(releasing)
