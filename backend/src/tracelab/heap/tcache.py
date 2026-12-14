"""Detect glibc tcache metadata written into a freed chunk.

When glibc (>= 2.32) puts a chunk on a tcache bin it overwrites the first word
of the user data with a *safe-linked* next pointer, ``(chunk >> 12) ^ next``, and
(>= 2.34) the second word with a random per-process ``tcache_key``. Reading a
struct at that address therefore shows tell-tale values: a first field equal to
``addr >> 12`` (empty bin), a first field that decodes to another chunk, or a "pointer"
field holding the key, which lies past the user address space. Any of these means the
block was released by a path the source-level ``free()`` tracking did not see.

A live pointer must never pass for one of them. Within the block's own page any address
may decode to a chunk by chance, so a first field that is a possible pointer, aligned for
what it points at, is no evidence. A freed block whose encoded link happens to be aligned
is then missed: this is a backstop behind the allocation journal, and a missed release
costs less than a live block shown as freed.

A freshly allocated chunk carries the *same* bytes until the program initialises
it, so callers only trust this signal for blocks whose contents were already
observed clean (see :attr:`HeapBlock.observed_clean`).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

from tracelab.gdb.mi_values import parse_scalar
from tracelab.heap.address_space import (
    extract_hex_address,
    is_beyond_user_space,
    is_null_or_invalid_address,
)

_LOW32 = 0xFFFFFFFF
_PAGE_SHIFT = 12
_POINTER_ALIGN_MASK = 0x7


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


def _possible_pointer(raw: str, value: int, decl: str, alignment_of: Callable[[str], int]) -> bool:
    """GDB printed an address (pointers come in hex) the program itself may have stored."""
    return (
        extract_hex_address(raw) is not None
        and not is_beyond_user_space(value)
        and value % alignment_of(decl) == 0
    )


def looks_tcache_poisoned(
    address: str,
    raw_fields: Mapping[str, str],
    field_types: Mapping[str, str],
    is_known_chunk: Callable[[str], bool],
    alignment_of: Callable[[str], int],
) -> bool:
    """``alignment_of`` gives the alignment of what a pointer type points at (1: unknown)."""
    try:
        addr = int(address, 16)
    except ValueError:
        return False
    key = addr >> _PAGE_SHIFT

    first_name, first_raw = next(iter(raw_fields.items()), ("", ""))
    first = _as_int(first_raw)
    if first is not None and first > 0:
        low_first = first & _LOW32
        low_key = key & _LOW32
        if first == key or low_first == low_key:
            return True
        decoded = (addr & ~_LOW32) | (low_first ^ low_key)
        same_page_chunk = (decoded >> _PAGE_SHIFT) == key and (decoded & 0xF) == 0
        if (
            decoded != addr
            and (same_page_chunk or is_known_chunk(hex(decoded)))
            and not _possible_pointer(
                first_raw, first, field_types.get(first_name, ""), alignment_of
            )
        ):
            return True

    for name, raw in raw_fields.items():
        decl = field_types.get(name, "")
        if "*" not in decl or "{" in decl or "(" in decl or is_null_or_invalid_address(raw):
            continue
        target = extract_hex_address(raw)
        if target is None:
            continue
        value = int(target, 16)
        if value & _POINTER_ALIGN_MASK and is_beyond_user_space(value):
            return True
    return False
