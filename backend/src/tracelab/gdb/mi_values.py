"""Parsers for GDB value strings returned by ``-data-evaluate-expression``.

GDB prints C values in a compact textual syntax::

    42                      int
    65 'A'                  char (code + literal)
    0x4052a0                pointer
    0x4052a0 <node_pool>    pointer with symbol
    {1, 2, 0 <repeats 8 times>}
    {key = 3, next = 0x0, tag = 44 ','}

All splitting is quote- and brace-aware so char literals such as ``'{'`` or
``','`` never break a field apart.
"""

from __future__ import annotations

import functools
import itertools
import math
import re
from collections.abc import Iterable

Scalar = int | float | str

# Integers at or above this magnitude (or equal to a classic sentinel) are shown
# as infinity: INT_MAX, 0x3f3f3f3f, 1e9 and friends are idiomatic "unreached"
# markers in shortest-path / DP code.
INT_MAX_THRESHOLD = 1_000_000_000
INF_SENTINEL_VALUES = frozenset(
    {2147483647, 1061109567, 1000000000, 999999999, 999999, 99999, 65535}
)
INFINITY_SYMBOL = "∞"

_CHAR_SCALAR_RE = re.compile(r"^-?\d+\s+'.*'$")
_REPEAT_ELEM_RE = re.compile(r"^(.+?)\s*<repeats\s+(\d+)\s+times>$")


@functools.lru_cache(maxsize=8192)
def parse_scalar(raw: str) -> Scalar:
    """Convert a GDB scalar rendering into ``int``/``float``, or keep the string.

    Pointers are normalised to their lowercase ``0x…`` address with any
    ``<symbol>`` suffix dropped; char values become their integer code. Cached: the
    results are immutable and a trace renders the same texts on every stop.
    """
    text = raw.strip()
    if not text:
        return text
    head = text[0]
    if not (head.isdigit() or head == "-"):
        return text
    if "'" in text and _CHAR_SCALAR_RE.match(text):
        return int(text.split(None, 1)[0])
    token = text.split(None, 1)[0]
    try:
        if token.lower().startswith(("0x", "-0x")):
            return hex(int(token, 16))
        if any(c in token for c in ".eE"):
            value = float(token)
            return value if math.isfinite(value) else text  # a long double past DBL_MAX
        return int(token)
    except ValueError:
        return text


def is_infinity_like(value: object) -> bool:
    return type(value) is int and (value >= INT_MAX_THRESHOLD or value in INF_SENTINEL_VALUES)


def format_scalar_val(value: Scalar) -> Scalar:
    """Render sentinel "infinity" integers as ``∞`` for display."""
    return INFINITY_SYMBOL if is_infinity_like(value) else value


def split_top_level(inner: str) -> list[str]:
    """Split on commas that sit outside quotes and outside nested ``{}``."""
    if "{" not in inner and "'" not in inner and '"' not in inner:
        return [tok.strip() for tok in inner.split(",") if tok.strip()]

    tokens: list[str] = []
    depth = 0
    in_single = in_double = False
    start = idx = 0
    n = len(inner)
    while idx < n:
        ch = inner[idx]
        if ch == "\\" and (in_single or in_double):
            idx += 2
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif not in_single and not in_double:
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth = max(0, depth - 1)
            elif ch == "," and depth == 0:
                tok = inner[start:idx].strip()
                if tok:
                    tokens.append(tok)
                start = idx + 1
        idx += 1
    tail = inner[start:].strip()
    if tail:
        tokens.append(tail)
    return tokens


def _is_braced(text: str) -> bool:
    return text.startswith("{") and text.endswith("}")


def parse_gdb_array(raw: str, max_elems: int = 256) -> list[Scalar]:
    """Parse ``{a, b, c <repeats N times>}`` into at most ``max_elems`` items.

    Nested aggregates (struct elements, matrix rows) are kept as their raw
    ``{…}`` strings so callers can parse them with the appropriate schema.
    """
    text = raw.strip()
    if not _is_braced(text):
        return []
    inner = text[1:-1].strip()
    if not inner or max_elems <= 0:
        return []

    out: list[Scalar] = []
    for part in split_top_level(inner):
        if "<repeats " in part:
            rep = _REPEAT_ELEM_RE.match(part)
            if rep:
                base = rep.group(1).strip()
                count = min(int(rep.group(2)), max_elems - len(out))
                if count <= 0:
                    break
                item: Scalar = base if _is_braced(base) else parse_scalar(base)
                out.extend([item] * count)
                if len(out) >= max_elems:
                    break
                continue
        out.append(part if _is_braced(part) else parse_scalar(part))
        if len(out) >= max_elems:
            break
    return out[:max_elems]


def member_keys(names: Iterable[str]) -> list[str]:
    """One key per struct member: its name, or ``<anonymous N>`` (counted from 1) for an
    unnamed struct or union, so two of them never share a key."""
    unnamed = itertools.count(1)
    return [name or f"<anonymous {next(unnamed)}>" for name in names]


def parse_gdb_struct_body(raw: str) -> dict[str, str]:
    """Parse ``{a = 1, b = {1, 2}, {x = 3}}`` into ``{field: raw_value}``; the last member
    has no name (see :func:`member_keys`)."""
    start = raw.find("{")
    end = raw.rfind("}")
    if start == -1 or end <= start:
        return {}
    inner = raw[start + 1 : end].strip()
    members: list[tuple[str, str]] = []
    for tok in split_top_level(inner):
        eq = tok.find("=")
        if tok.startswith("{"):
            members.append(("", tok))
        elif eq != -1:
            members.append((tok[:eq].strip(), tok[eq + 1 :].strip()))
    keys = member_keys(name for name, _ in members)
    return dict(zip(keys, (text for _, text in members), strict=True))
