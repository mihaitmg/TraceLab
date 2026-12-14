"""Array shapes read from type spellings as GDB prints them (no debugger query).

``int [3][4]`` is an array of rows; ``int (*)[4]`` is a pointer to one, which is also how
a parameter written ``int m[][4]`` is declared. The number in a pointer to array is the
row's length: it bounds ``m[i][j]``, never ``m[i]``.
"""

from __future__ import annotations

import re

from tracelab.dwarf.ptype_parser import POINTER_TYPE_RE, strip_qualifiers

_ARRAY_TYPE_RE = re.compile(r"^([^()]*?)\s*\[(\d+)\]((?:\s*\[\d+\])*)$")
"""Without parentheses: ``int (*[3])[4]`` and ``int (*[2])(int)`` have no plain element."""
_POINTER_TO_ARRAY_RE = re.compile(r"^([^()]*?)\s*\((\*+)\s*\)\s*((?:\[\d+\])+)$")


def leading_dimension(decl: str) -> int | None:
    """``N`` of ``T [N]`` / ``T [N][M]``; ``None`` for anything that is not a fixed array."""
    match = _ARRAY_TYPE_RE.match(strip_qualifiers(decl))
    return int(match.group(2)) if match else None


def subscript_type(decl: str) -> str | None:
    """Type of ``x[i]`` for ``x`` of type ``decl`` when it is spelled as an array or pointer."""
    clean = strip_qualifiers(decl)
    match = _ARRAY_TYPE_RE.match(clean)
    if match:
        rest = match.group(3).strip()
        return f"{match.group(1).strip()} {rest}".strip() if rest else match.group(1).strip()
    row = _POINTER_TO_ARRAY_RE.match(clean)
    if row:
        base, stars, dims = row.groups()
        if len(stars) > 1:
            return f"{base} ({stars[1:]}){dims}"
        return f"{base}{dims}" if base.endswith("*") else f"{base} {dims}"
    pointer = POINTER_TYPE_RE.match(clean)
    return pointer.group(1).strip() if pointer else None


def points_at_array(decl: str) -> bool:
    """``decl`` is a pointer to a fixed array (``int (*)[4]``)."""
    row = _POINTER_TO_ARRAY_RE.match(strip_qualifiers(decl))
    return row is not None and row.group(2) == "*"
