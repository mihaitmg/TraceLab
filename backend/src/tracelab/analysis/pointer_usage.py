"""Classify how a function uses a pointer variable."""

from __future__ import annotations

import re
from functools import lru_cache

from tracelab.analysis.c_lexicon import C_SYNTAX_KEYWORDS


@lru_cache(maxsize=1024)
def is_scalar_reference_pointer(body: str, ptr_name: str) -> bool:
    """True when ``ptr_name`` is only used as an out-parameter (``*p = ...``).

    Such pointers (``void swap(int *a, int *b)``) reference a single scalar, so
    they must not be rendered as buffers. Any subscript, pointer arithmetic or
    allocation into the pointer disqualifies it.
    """
    name = ptr_name.rsplit(":", maxsplit=1)[-1].strip()
    if not body or not name:
        return False
    esc = re.escape(name)
    if re.search(rf"\b{esc}\s*\[", body):
        return False
    pointer_arith = (
        rf"\*\s*\(\s*(?:{esc}\s*[\+\-]|[^\)]+\+\s*{esc}\b)"
        rf"|\b{esc}\s*(?:\+\+|--|\+=|-=)"
        rf"|(?:\+\+|--)\s*{esc}\b"
    )
    if re.search(pointer_arith, body):
        return False
    if re.search(rf"\b{esc}\s*=\s*(?:\([^\)]*\)\s*)?(?:malloc|calloc|realloc)\s*\(", body):
        return False
    return any(
        _is_unary_star(body, m.start()) for m in re.finditer(rf"\*\s*{esc}\b(?!\s*\[)", body)
    )


_OPERAND_END_RE = re.compile(r"([a-zA-Z0-9_]+|[\)\]])\s*$")
_ADDRESS_OF_LOCAL_RE = re.compile(r"(?<!&)&(?!&)\s*([a-zA-Z_][a-zA-Z0-9_]*)\b(?!\s*(?:\[|\.|->))")
_VALUE_END_RE = re.compile(r"([a-zA-Z0-9_]+|\])\s*$")


@lru_cache(maxsize=256)
def address_taken_names(body: str) -> frozenset[str]:
    """Variables whose own address is taken in ``body`` (``swap(&x, &y)``, ``p = &head``).

    While its frame is suspended, only such a variable can change: a callee writes it
    through the pointer. ``&a[i]``, ``&s.f`` and ``&p->f`` address an element or a
    field rather than the variable itself. The scan is deliberately liberal (a
    ``(T *)&x`` cast counts), since a false positive only costs one extra read.
    """
    names: set[str] = set()
    for match in _ADDRESS_OF_LOCAL_RE.finditer(body):
        before = _VALUE_END_RE.search(body, 0, match.start())
        if before is not None and before.group(1) not in C_SYNTAX_KEYWORDS | {"return", "case"}:
            continue  # binary ``a & b``
        names.add(match.group(1))
    return frozenset(names)


def _is_unary_star(text: str, star: int) -> bool:
    """A ``*`` is a dereference unless it follows an operand (``a * b``, ``f() * b``)."""
    match = _OPERAND_END_RE.search(text, 0, star)
    if match is None:
        return True
    token = match.group(1)
    return token in C_SYNTAX_KEYWORDS or token in {"return", "case"}
