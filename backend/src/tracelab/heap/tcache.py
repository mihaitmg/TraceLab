"""Detect glibc tcache metadata written into a freed chunk.

When glibc (>= 2.32) puts a chunk on a tcache bin it overwrites the first word
of the user data with a *safe-linked* next pointer, ``(chunk >> 12) ^ next``, and
(>= 2.34) the second word with a random per-process ``tcache_key``. Reading a
struct at that address therefore shows tell-tale values: a first field equal to
``addr >> 12`` (empty bin), a first field that decodes to another known chunk in
the same page range, or a "pointer" field that is misaligned or points at the
tcache header page. Any of these means the block was released by a path the
source-level ``free()`` tracking did not see.

A freshly allocated chunk carries the *same* bytes until the program initialises
it, so callers only trust this signal for blocks whose contents were already
observed clean (see :attr:`HeapBlock.observed_clean`).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

from tracelab.gdb.mi_values import parse_scalar
from tracelab.heap.address_space import extract_hex_address, is_null_or_invalid_address

_LOW32 = 0xFFFFFFFF
_PAGE_SHIFT = 12
_POINTER_ALIGN_MASK = 0x7
_TCACHE_HEADER_OFFSET = 0x010
_BYTE_POINTEE_TOKENS = ("char", "void", "int8_t", "_Bool", "bool")
"""Pointers to these may legitimately hold odd addresses (string offsets, buffers)."""


def _as_int(raw: str) -> int | None:
    value = parse_scalar(raw)
    if isinstance(value, str) and value.lower().startswith("0x"):
        try:
            return int(value, 16)
        except ValueError:
            return None
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def looks_tcache_poisoned(
    address: str,
    raw_fields: Mapping[str, str],
    field_types: Mapping[str, str],
    is_known_chunk: Callable[[str], bool],
) -> bool:
    try:
        addr = int(address, 16)
    except ValueError:
        return False
    key = addr >> _PAGE_SHIFT

    first = _as_int(next(iter(raw_fields.values()), ""))
    if first is not None and first > 0:
        low_first = first & _LOW32
        low_key = key & _LOW32
        if first == key or low_first == low_key:
            return True
        decoded = (addr & ~_LOW32) | (low_first ^ low_key)
        if decoded != addr and is_known_chunk(hex(decoded)):
            return True
        if decoded != addr and (decoded >> _PAGE_SHIFT) == key and (decoded & 0xF) == 0:
            return True

    for name, raw in raw_fields.items():
        decl = field_types.get(name, "")
        if "*" not in decl or "{" in decl or "(" in decl or is_null_or_invalid_address(raw):
            continue
        target = extract_hex_address(raw)
        if target is None:
            continue
        value = int(target, 16)
        byte_pointer = any(tok in decl for tok in _BYTE_POINTEE_TOKENS)
        if value & _POINTER_ALIGN_MASK and not byte_pointer:
            return True
        if (value & 0xFFF) == _TCACHE_HEADER_OFFSET and not is_known_chunk(target):
            return True
    return False
