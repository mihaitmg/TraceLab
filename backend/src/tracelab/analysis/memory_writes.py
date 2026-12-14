"""Does a statement write memory through a pointer, whatever the shape of the lvalue?

:mod:`tracelab.analysis.memory_access` names the pointer behind an access, so it skips
the shapes it cannot follow (casts, pointer arithmetic, ``**pp``). Dropping cached heap
contents needs the opposite bias: every assignment counts as a write through a pointer
unless its target is a plain variable (``x``, ``s.f``) or a name being declared.
"""

from __future__ import annotations

import re

from tracelab.analysis.c_lexicon import C_CONTROL_KEYWORDS, IDENT
from tracelab.analysis.declarations import parse_declaration
from tracelab.analysis.evaluation_guards import guarded_pieces, strip_sizeof
from tracelab.analysis.memory_access import strip_leading_keywords

_OPERATOR_RE = re.compile(r"\+\+|--|->|==|!=|<<=|>>=|<=|>=|[-+*/%&|^]?=")
_COMPARISONS = frozenset({"==", "!=", "<=", ">=", "->"})
_PLAIN_TARGET_RE = re.compile(rf"^{IDENT}(?:\s*\.\s*{IDENT})*$")
_DESIGNATOR_RE = re.compile(rf"^(?:\s*(?:\.\s*{IDENT}|\[[^\]]*\]))+\s*$")
"""``.x`` / ``[2]`` in an initializer: no lvalue starts this way."""
_PATH_BEFORE_RE = re.compile(rf"({IDENT}(?:\s*\.\s*{IDENT})*)\s*$")
_PATH_AFTER_RE = re.compile(rf"\s*{IDENT}(?:\s*\.\s*{IDENT})*\s*(?!\s|->|\[|\w|\.)")


def writes_through_pointer(statement: str) -> bool:
    """``statement`` may write memory a pointer addresses (``*p``, ``a[i]``, ``p->f``, a
    cast, any lvalue that is not a plain variable)."""
    return any(
        _piece_writes(*strip_leading_keywords(piece.text, piece.may_declare))
        for piece in guarded_pieces(strip_sizeof(statement))
    )


def _piece_writes(text: str, may_declare: bool) -> bool:
    declares = may_declare and bool(parse_declaration(text))
    for match in _OPERATOR_RE.finditer(text):
        operator = match.group(0)
        if operator in _COMPARISONS:
            continue
        before = text[: match.start()]
        if operator in ("++", "--"):
            if not _steps_plain_variable(before, text[match.end() :]):
                return True
            continue
        target, depth, follows = _assignment_target(before)
        if declares and depth == 0 and follows in ("", ","):
            continue  # ``int *q = p, a[2] = …``: an initializer, unlike ``= a[1] = b``
        if not (_PLAIN_TARGET_RE.match(target) or _DESIGNATOR_RE.match(target)):
            return True
    return False


def _steps_plain_variable(before: str, after: str) -> bool:
    """The operand of a ``++`` / ``--`` between ``before`` and ``after`` is a variable."""
    left = before.rstrip()
    path = _PATH_BEFORE_RE.search(left)
    if path is not None and path.group(1) not in C_CONTROL_KEYWORDS:
        return not left[: path.start()].rstrip().endswith((".", "->"))
    if left.endswith((")", "]")):
        return False
    return _PATH_AFTER_RE.match(after) is not None


def _assignment_target(before: str) -> tuple[str, int, str]:
    """The lvalue ending ``before``, how many brackets around it are still open and the
    character it follows (``""`` when it starts the statement)."""
    nested = 0
    start = 0
    follows = ""
    for idx in range(len(before) - 1, -1, -1):
        char = before[idx]
        if char in ")]":
            nested += 1
        elif nested:
            nested -= char in "(["
        elif char in "([,=?:":
            start = idx + 1
            follows = char
            break
    outside = before[:start]
    opened = sum(outside.count(c) for c in "([") - sum(outside.count(c) for c in ")]")
    return before[start:].strip(), max(0, opened), follows
