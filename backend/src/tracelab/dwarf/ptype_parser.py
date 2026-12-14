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

from tracelab.gdb.mi_values import member_keys

FIXED_ARRAY_RE = re.compile(r"^([a-zA-Z_][a-zA-Z0-9_\s\*]*?)\s*\[(\d+)\]$")
FIXED_2D_ARRAY_RE = re.compile(r"^([a-zA-Z_][a-zA-Z0-9_\s\*]*?)\s*\[(\d+)\]\s*\[(\d+)\]$")
POINTER_TYPE_RE = re.compile(r"^([a-zA-Z_][a-zA-Z0-9_\s\*]*?)\s*\*$")
STRUCT_HEADER_RE = re.compile(r"type\s*=\s*(struct\s+[a-zA-Z_][a-zA-Z0-9_]*)")
_ARRAY_DIMS_RE = re.compile(r"(?:\s*\[\d*\])+$")
_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/")
_OFFSET_LINE_RE = re.compile(r"^/\*\s*(\d+)(:\s*\d+)?\s*\|\s*\d+\s*\*/")
"""``/*      8      |       2 */``; a bit-field adds its first bit: ``/*   1: 3   | …``."""
_TOTAL_SIZE_RE = re.compile(r"/\* total size \(bytes\):\s*(\d+) \*/")
_FIELD_LINE_RE = re.compile(r"^(.+?[\s\*]+)([a-zA-Z_][a-zA-Z0-9_]*)((?:\[\d*\])*)$")
_NESTED_FIELD_RE = re.compile(
    r"^([^()]*\((?:[\s\*(]|\b(?:const|volatile|restrict)\b)*\*(?:\s|\b(?:const|volatile|restrict)\b)*)"
    r"([a-zA-Z_][a-zA-Z0-9_]*)(.*)$"
)
"""``int (*mat)[4]``, ``void (*(*pick)(int))(void *)``: the name follows the innermost ``*``."""
_BIT_WIDTH_RE = re.compile(r"\s*:\s*\d+$")
_QUALIFIER_RE = re.compile(r"\b(?:const|volatile|restrict)\b")
_SPACES_RE = re.compile(r"\s+")


@lru_cache(maxsize=4096)
def strip_qualifiers(type_name: str) -> str:
    """Drop cv-qualifiers and normalise whitespace (``const char *`` -> ``char *``).

    Pure and called for every type lookup, so a program's few spellings are cached.
    """
    text = _QUALIFIER_RE.sub(" ", type_name)
    return _SPACES_RE.sub(" ", text).replace("* *", "**").strip()


def untagged_aggregate(decl: str) -> tuple[str, str] | None:
    """``(body, declarator)`` of a type spelled by its members, which no ``ptype`` query can
    look up: ``struct { int x; } *`` -> ``("struct { int x; }", "*")``."""
    end = decl.rfind("}")
    if end == -1 or "{" not in decl:
        return None
    return decl[: end + 1].strip(), decl[end + 1 :].strip()


def _declarations(body: str) -> list[str]:
    """The member declarations of a struct body, split at its own ``;`` only."""
    found: list[str] = []
    depth = start = 0
    for i, char in enumerate(body):
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
        elif char == ";" and depth == 0:
            found.append(body[start:i].strip())
            start = i + 1
    return found


def parse_ptype_fields(ptype_output: str) -> dict[str, str]:
    """``{field_name: declared_type}`` in declaration order; arrays keep ``[N]``.

    A member of an untagged type keeps the whole body in its type
    (``union { int a; float b; }``), and a member without a name gets the key
    :func:`member_keys` gives it, the one its value is read under.
    """
    start = ptype_output.find("{")
    end = ptype_output.rfind("}")
    if start == -1 or end <= start:
        return {}
    body = _SPACES_RE.sub(" ", _BLOCK_COMMENT_RE.sub("", ptype_output[start + 1 : end]))
    members: list[tuple[str, str]] = []
    for declaration in _declarations(body):
        untagged = untagged_aggregate(declaration)
        # The body stands in as a plain word, so one pattern reads every declarator.
        text = f"untagged {untagged[1]}" if untagged else declaration
        if untagged and not untagged[1]:
            members.append(("", untagged[0]))
            continue
        pattern = _NESTED_FIELD_RE if "(" in text else _FIELD_LINE_RE
        match = pattern.match(_BIT_WIDTH_RE.sub("", text))
        if match is None:
            continue
        base = match.group(1).strip()
        if untagged:
            base = f"{untagged[0]} {base.removeprefix('untagged').strip()}".strip()
        members.append((match.group(2), f"{base}{match.group(3)}"))
    keys = member_keys([name for name, _ in members])
    return dict(zip(keys, (decl for _, decl in members), strict=True))


def parse_ptype_offsets(dump: str) -> tuple[list[int | None], int] | None:
    """``(member offsets, total size)`` of a struct from its ``ptype /o`` dump.

    The members are the struct's own, in declaration order; a bit-field has no byte
    offset of its own and reads as ``None``.
    """
    offsets: list[int | None] = []
    size: int | None = None
    depth = 0
    for line in dump.splitlines():
        member = _OFFSET_LINE_RE.match(line)
        if member is not None and depth == 1:
            offsets.append(None if member.group(2) else int(member.group(1)))
        total = _TOTAL_SIZE_RE.search(line)
        if total is not None and depth == 1:
            size = int(total.group(1))
        depth += line.count("{") - line.count("}")
    return None if size is None else (offsets, size)


def ptype_struct_header(ptype_output: str) -> str | None:
    """Canonical ``struct Tag`` of a ``ptype`` dump (``None`` for anonymous structs)."""
    match = STRUCT_HEADER_RE.search(ptype_output)
    return match.group(1).strip() if match else None


def ptype_tail(ptype_output: str) -> str:
    """Declarator text after the closing brace: ``""``, ``"*"``, ``"[4]"``, ``"*(*)(int)"``…"""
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
