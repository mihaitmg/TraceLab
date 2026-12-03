"""Null-pointer guards and address-space classification.

These checks run **before** any dereference expression is built, so a pointer
such as ``AVLNode *T2 = x->right;`` holding ``0x0`` never reaches GDB as
``*((struct AVLNode *)0x0)`` and never produces a fatal memory read.

The address windows assume the binary is linked with ``-no-pie`` (text/data
start at 0x400000) and that the stack and shared-library mappings live in the
canonical ``0x7f…`` user range on x86-64 Linux.
"""

from __future__ import annotations

import re

LOW_ADDRESS_GUARD = 0x1000
"""Anything below the first page is treated as NULL-ish (offset-from-NULL derefs)."""
MIN_DATA_ADDRESS = 0x402000
"""Lowest address considered user heap/data for a -no-pie binary."""
MMAP_STACK_LOW = 0x7F0000000000
STACK_HIGH_STRUCT = 0x7FFFFFF00000
STACK_HIGH_BUFFER = 0x7FFFFFE00000

_HEX_ADDR_RE = re.compile(r"(0x[0-9a-fA-F]+)")
_ZERO_HEX_RE = re.compile(r"^0x0+$")
_INT_LITERAL_RE = re.compile(r"^-?\d+$")
_NULL_TOKENS = frozenset({"0", "0x0", "0x00", "null", "(nil)", "<optimized out>"})


def is_null_or_invalid_address(raw: str | None) -> bool:
    """True for NULL, unreadable, optimized-out or first-page addresses."""
    if raw is None:
        return True
    text = str(raw).strip().lower()
    if not text or text in _NULL_TOKENS:
        return True
    if "cannot access memory" in text or _ZERO_HEX_RE.match(text):
        return True
    match = _HEX_ADDR_RE.search(text)
    if match:
        return int(match.group(1), 16) < LOW_ADDRESS_GUARD
    if _INT_LITERAL_RE.match(text):
        return int(text) < LOW_ADDRESS_GUARD
    return False


def extract_hex_address(raw: str | None) -> str | None:
    """Return the canonical ``0x…`` address in ``raw`` or ``None`` if NULL/invalid."""
    if raw is None or is_null_or_invalid_address(raw):
        return None
    match = _HEX_ADDR_RE.search(str(raw))
    if not match:
        return None
    value = int(match.group(1), 16)
    return hex(value) if value >= LOW_ADDRESS_GUARD else None


def is_explicit_null(raw: str | None, *, is_known_pointer: bool = False) -> bool:
    """True only for an exact NULL (unlike the broader invalid-address guard)."""
    if raw is None:
        return True
    text = str(raw).strip().lower()
    if text in {"0x0", "null", "(nil)"} or _ZERO_HEX_RE.match(text):
        return True
    if is_known_pointer and text == "0":
        return True
    match = _HEX_ADDR_RE.search(text)
    return match is not None and int(match.group(1), 16) == 0


def _as_int(addr: str | None) -> int | None:
    if not addr or is_null_or_invalid_address(addr):
        return None
    try:
        return int(addr, 16)
    except ValueError:
        return None


def is_valid_heap_or_data_address(addr: str | None) -> bool:
    """Address plausibly inside heap/.data/.bss (struct nodes, pointer tables)."""
    value = _as_int(addr)
    if value is None or value < MIN_DATA_ADDRESS:
        return False
    return not (MMAP_STACK_LOW <= value < STACK_HIGH_STRUCT)


def is_valid_memory_buffer_address(addr: str | None) -> bool:
    """Address plausibly inside a primitive buffer (heap/data; stack frames excluded)."""
    value = _as_int(addr)
    if value is None or value < MIN_DATA_ADDRESS:
        return False
    return not (MMAP_STACK_LOW <= value < STACK_HIGH_BUFFER)
