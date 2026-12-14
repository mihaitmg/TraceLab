"""C declaration statement parsing.

Handles single and multi-declarator statements (``int left = 0, right = n - 1;``),
pointer declarators (``AVLNode *T2 = x->right;``), array declarators with brace
initializers, and ``for`` loop init clauses. Anything that is not a declaration
(an expression statement, a control statement, a label) yields no declarators.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from tracelab.analysis.c_lexicon import (
    C_CONTROL_KEYWORDS,
    C_SYNTAX_KEYWORDS,
    C_TYPE_MODIFIERS,
    IDENT,
    STATEMENT_KEYWORDS,
)

_TRAILING_DIMS_RE = re.compile(r"(\s*\[[^\]]*\])+$")
# The type and the declarator name are always separated by whitespace or ``*``, so a
# lone identifier (``total = 0``) is never split into a type ``t`` and a name ``otal``.
_FIRST_DECLARATOR_RE = re.compile(
    r"^([a-zA-Z_][a-zA-Z0-9_\s\*]*?)(?:\s+|\s*\*[\s\*]*)([a-zA-Z_][a-zA-Z0-9_]*)$"
)
_EXTRA_DECLARATOR_RE = re.compile(r"^[\s\*]*([a-zA-Z_][a-zA-Z0-9_]*)\s*(?:\[[^\]]*\])*\s*$")
_TYPE_TOKEN_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
_PAREN_DECLARATOR_RE = re.compile(
    rf"^\(\s*\*(?:[\s*(]|(?:const|volatile|restrict)\b)*({IDENT})\s*(?=[\[()])"
)
"""``(*name``, ``(*name[2]``, ``(*(*name)[3]``: pointers bound to a name by parentheses."""
_PARAM_NAME_RE = re.compile(r"([a-zA-Z_][a-zA-Z0-9_]*)\s*$")


@dataclass(frozen=True, slots=True)
class Declarator:
    name: str
    has_init: bool


def split_c_declarators(text: str) -> list[str]:
    """Split on commas outside ``()``, ``[]``, ``{}`` and quotes."""
    parts: list[str] = []
    depth = 0
    in_single = in_double = False
    start = idx = 0
    n = len(text)
    while idx < n:
        ch = text[idx]
        if ch == "\\" and (in_single or in_double):
            idx += 2
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif not in_single and not in_double:
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth = max(0, depth - 1)
            elif ch == "," and depth == 0:
                piece = text[start:idx].strip()
                if piece:
                    parts.append(piece)
                start = idx + 1
        idx += 1
    tail = text[start:].strip()
    if tail:
        parts.append(tail)
    return parts


def _top_level_eq(item: str) -> int:
    """Index of the initializer ``=`` (not part of ``==``/``<=``/...) or -1."""
    depth = 0
    for idx, ch in enumerate(item):
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        elif ch == "=" and depth == 0:
            prev = item[idx - 1] if idx else ""
            nxt = item[idx + 1] if idx + 1 < len(item) else ""
            if nxt != "=" and prev not in "=!<>+-*/%&|^":
                return idx
            return -1
    return -1


def _starts_with_statement_keyword(stmt: str) -> bool:
    return any(
        stmt == kw or stmt.startswith((f"{kw} ", f"{kw}(", f"{kw}{{")) for kw in STATEMENT_KEYWORDS
    )


def parse_declaration(stmt: str) -> list[Declarator]:
    """Parse one statement into its declarators; ``[]`` when it is not a declaration."""
    text = stmt.strip().rstrip(";").strip()
    if not text or _starts_with_statement_keyword(text):
        return []

    items = split_c_declarators(text)
    if not items:
        return []

    first = items[0]
    eq = _top_level_eq(first)
    lhs = first[:eq].strip() if eq != -1 else first.strip()
    lhs = _TRAILING_DIMS_RE.sub("", lhs).strip()

    match = _FIRST_DECLARATOR_RE.match(lhs)
    if not match:
        return []
    type_prefix = match.group(1).strip()
    first_name = match.group(2)
    if not type_prefix or first_name in C_SYNTAX_KEYWORDS:
        return []

    type_tokens = [tok for tok in re.split(r"[\s\*]+", type_prefix) if tok]
    if not type_tokens:
        return []
    for tok in type_tokens:
        if tok in C_CONTROL_KEYWORDS and tok not in C_TYPE_MODIFIERS:
            return []
        if not _TYPE_TOKEN_RE.match(tok):
            return []

    results = [Declarator(first_name, eq != -1)]
    for extra in items[1:]:
        extra_eq = _top_level_eq(extra)
        extra_lhs = extra[:extra_eq].strip() if extra_eq != -1 else extra.strip()
        ext = _EXTRA_DECLARATOR_RE.match(extra_lhs)
        if ext and ext.group(1) not in C_SYNTAX_KEYWORDS:
            results.append(Declarator(ext.group(1), extra_eq != -1))
    return results


def declares_in_parentheses(stmt: str) -> bool:
    """``stmt`` declares a name inside parentheses: ``int (*ft[2])(int) = …``, ``Row (*r)[4]``.

    A call reads the same when its name could be a type, so an unknown word counts as one
    only when a space or a ``*`` follows it: ``get(*i)[3] = 1`` stays an expression.
    """
    open_idx = stmt.find("(")
    if open_idx <= 0:
        return False
    head = stmt[:open_idx]
    words = re.split(r"[\s*]+", head.strip("* \t\n"))
    if not all(_TYPE_TOKEN_RE.match(word) for word in words):
        return False
    if any(word in C_CONTROL_KEYWORDS or word in STATEMENT_KEYWORDS for word in words):
        return False
    if not head.endswith((" ", "\t", "\n", "*")) and words[-1] not in C_SYNTAX_KEYWORDS:
        return False
    eq = _top_level_eq(stmt)
    first = split_c_declarators(stmt[:eq] if eq != -1 else stmt)[0]
    return parenthesised_name(first[open_idx:]) is not None


def parenthesised_name(declarator: str) -> str | None:
    """``ft`` of ``(*ft[2])(int)``; ``None`` unless only ``(…)`` / ``[…]`` follow the group."""
    match = _PAREN_DECLARATOR_RE.match(declarator)
    if match is None or match.group(1) in C_SYNTAX_KEYWORDS:
        return None
    groups = 0
    depth = 0
    for char in declarator.rstrip("; \t\n"):
        if char in "([":
            groups += depth == 0
            depth += 1
        elif char in ")]":
            depth -= 1
        elif depth == 0 and not char.isspace():
            return None
    return match.group(1) if groups > 1 and depth == 0 else None


def parse_parameter_names(params: str) -> list[str]:
    """Names declared in a function parameter list (``int *a, int n``)."""
    text = params.strip()
    if not text or text == "void":
        return []
    names: list[str] = []
    for part in split_c_declarators(text):
        stripped = _TRAILING_DIMS_RE.sub("", part).strip()
        if "(" in stripped:  # function-pointer parameter: int (*cmp)(int, int)
            inner = re.search(r"\(\s*\*\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\)", stripped)
            if inner:
                names.append(inner.group(1))
            continue
        match = _PARAM_NAME_RE.search(stripped)
        if match and match.group(1) not in C_SYNTAX_KEYWORDS and " " in stripped.replace("*", " "):
            names.append(match.group(1))
    return names
