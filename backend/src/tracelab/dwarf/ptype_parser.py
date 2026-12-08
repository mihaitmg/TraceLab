"""Parsers for GDB ``ptype`` output and C type spellings.

``ptype`` prints a type with every typedef resolved one level::

    type = struct Node {
        int key;
        struct Node *next;
        char tag[4];
    } *

These helpers extract the canonical struct name, the trailing pointer stars and
the ordered field declarations. They never interpret field *names*.
"""

from __future__ import annotations

import re
from functools import lru_cache

FIXED_ARRAY_RE = re.compile(r"^([a-zA-Z_][a-zA-Z0-9_\s\*]*?)\s*\[(\d+)\]$")
FIXED_2D_ARRAY_RE = re.compile(r"^([a-zA-Z_][a-zA-Z0-9_\s\*]*?)\s*\[(\d+)\]\s*\[(\d+)\]$")
POINTER_TYPE_RE = re.compile(r"^([a-zA-Z_][a-zA-Z0-9_\s\*]*?)\s*\*$")
STRUCT_HEADER_RE = re.compile(r"type\s*=\s*(struct\s+[a-zA-Z_][a-zA-Z0-9_]*)")
_ARRAY_DIMS_RE = re.compile(r"(?:\s*\[\d*\])+$")
_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/")
_FIELD_LINE_RE = re.compile(r"^(.+?[\s\*]+)([a-zA-Z_][a-zA-Z0-9_]*)((?:\[\d+\])*)$")
_QUALIFIER_RE = re.compile(r"\b(?:const|volatile|restrict)\b")
_SPACES_RE = re.compile(r"\s+")


@lru_cache(maxsize=4096)
def strip_qualifiers(type_name: str) -> str:
    """Drop cv-qualifiers and normalise whitespace (``const char *`` -> ``char *``).

    Pure and called for every type lookup, so a program's few spellings are cached.
    """
    text = _QUALIFIER_RE.sub(" ", type_name)
    return _SPACES_RE.sub(" ", text).replace("* *", "**").strip()


def parse_ptype_fields(ptype_output: str) -> dict[str, str]:
    """``{field_name: declared_type}`` in declaration order; arrays keep ``[N]``."""
    start = ptype_output.find("{")
    end = ptype_output.rfind("}")
    if start == -1 or end <= start:
        return {}
    fields: dict[str, str] = {}
    depth = 0
    nested_head = ""
    for raw_line in ptype_output[start + 1 : end].splitlines():
        line = _BLOCK_COMMENT_RE.sub("", raw_line).strip()
        # Nested aggregates: skip their members, keep the outer field as ``union {...}``.
        opened, closed = line.count("{"), line.count("}")
        if depth > 0 or opened:
            if depth == 0:
                nested_head = line[: line.find("{")].strip()
            depth += opened - closed
            if depth > 0 or not closed:
                continue
            name = line[line.rfind("}") + 1 :].strip().rstrip(";").strip()
            if name:
                fields[name] = f"{nested_head} {{...}}".strip()
            continue
        line = line.rstrip(";").strip()
        if not line:
            continue
        match = _FIELD_LINE_RE.match(line)
        if match:
            fields[match.group(2)] = f"{match.group(1).strip()}{match.group(3)}"
    return fields


def ptype_struct_header(ptype_output: str) -> str | None:
    """Canonical ``struct Tag`` of a ``ptype`` dump (``None`` for anonymous structs)."""
    match = STRUCT_HEADER_RE.search(ptype_output)
    return match.group(1).strip() if match else None


def ptype_tail(ptype_output: str) -> str:
    """Declarator text after the closing brace: ``""``, ``"*"`` or ``"**"``."""
    end = ptype_output.rfind("}")
    return ptype_output[end + 1 :].strip() if end != -1 else ""


def array_element_type(decl: str) -> str | None:
    match = FIXED_ARRAY_RE.match(decl.strip())
    return match.group(1).strip() if match else None


def array_length(decl: str) -> int | None:
    """Element count of a one-dimensional fixed array spelling (``long[8]`` -> 8)."""
    match = FIXED_ARRAY_RE.match(decl.strip())
    return int(match.group(2)) if match else None


def array_base_type(decl: str) -> str:
    """Innermost element type of an array of any rank (``int[3][4]`` -> ``int``).

    Any other spelling is returned unchanged (stripped).
    """
    return _ARRAY_DIMS_RE.sub("", decl.strip()).strip()
