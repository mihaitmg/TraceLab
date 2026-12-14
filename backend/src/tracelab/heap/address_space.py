"""Null-pointer guards and address-space classification.

These checks run **before** any dereference expression is built, so a pointer
such as ``AVLNode *T2 = x->right;`` holding ``0x0`` never reaches GDB as
``*((struct AVLNode *)0x0)`` and never produces a fatal memory read.

The address windows assume the binary is linked with ``-no-pie`` (text/data
start at 0x400000 on x86-64 and arm64) and that GDB disabled address-space
randomization. The kernel then maps the main stack in the last pages below the
top of the user address space, with shared libraries and large ``mmap`` chunks
just beneath it. That top depends on the CPU and the kernel (2**47 on x86-64,
usually 2**48 on arm64, 2**39 on some arm64 kernels), so the windows are
measured from it rather than fixed to the x86-64 ``0x7f…`` range.
"""

from __future__ import annotations

import functools
import platform
import re
from dataclasses import dataclass
from pathlib import Path

LOW_ADDRESS_GUARD = 0x1000
"""Anything below the first page is treated as NULL-ish (offset-from-NULL derefs)."""
MIN_DATA_ADDRESS = 0x402000
"""Lowest address considered user heap/data for a -no-pie binary."""
MAPPING_SPAN = 1 << 40
"""Width of the shared-library / ``mmap`` window below the stack (1 TiB)."""
STRUCT_STACK_SPAN = 0x100000
"""Topmost stack bytes whose struct nodes stay crawlable (1 MiB)."""
BUFFER_STACK_SPAN = 0x200000
"""Topmost stack bytes whose primitive buffers stay readable (2 MiB)."""
DEFAULT_USER_TOP = 1 << 47
"""x86-64's 4-level paging limit, assumed when nothing better is known."""
USER_TOP_BY_MACHINE = {
    "x86_64": 1 << 47,
    "amd64": 1 << 47,
    "aarch64": 1 << 48,
    "arm64": 1 << 48,
}
"""Usual user address-space size per ``platform.machine()``, without ``/proc``."""

_HEX_ADDR_RE = re.compile(r"(0x[0-9a-fA-F]+)")
_ZERO_HEX_RE = re.compile(r"^0x0+$")
_INT_LITERAL_RE = re.compile(r"^-?\d+$")
_NULL_TOKENS = frozenset({"0", "0x0", "0x00", "null", "(nil)", "<optimized out>"})
_STACK_MAPPING_RE = re.compile(r"^[0-9a-f]+-([0-9a-f]+) .*\[stack\]$", re.MULTILINE)


@dataclass(frozen=True, slots=True)
class AddressLayout:
    """Which pointer values may reference user heap, data or top-of-stack memory.

    ``user_top`` is the end of the user address space. Below it, from the top:
    the main stack (its topmost pages stay valid, so stack-allocated nodes and
    out-parameters are followed), then a window of shared libraries and ``mmap``
    regions that is rejected, then the binary's data, bss and brk heap.
    """

    user_top: int

    @property
    def mapping_floor(self) -> int:
        """Lowest address of the rejected library / ``mmap`` window."""
        return self.user_top - min(MAPPING_SPAN, self.user_top >> 2)

    def is_heap_or_data(self, value: int) -> bool:
        return self._outside_mappings(value, STRUCT_STACK_SPAN)

    def is_buffer(self, value: int) -> bool:
        return self._outside_mappings(value, BUFFER_STACK_SPAN)

    def _outside_mappings(self, value: int, stack_span: int) -> bool:
        if value < MIN_DATA_ADDRESS:
            return False
        return not (self.mapping_floor <= value < self.user_top - stack_span)


def user_address_space_top(maps: str | None, machine: str) -> int:
    """The end of the user address space, from ``/proc/<pid>/maps`` text if given.

    The kernel places the main stack's top within a few GiB of that end (even
    with ASLR on), so rounding the ``[stack]`` mapping's end up to a power of
    two recovers it for any virtual-address size. Without maps, fall back to the
    usual size for ``machine``.
    """
    if maps:
        match = _STACK_MAPPING_RE.search(maps)
        if match:
            end = int(match.group(1), 16)
            return 1 << (end - 1).bit_length()
    return USER_TOP_BY_MACHINE.get(machine.lower(), DEFAULT_USER_TOP)


@functools.cache
def host_layout() -> AddressLayout:
    """The layout of programs traced on this machine (GDB runs them on this kernel)."""
    try:
        maps: str | None = Path("/proc/self/maps").read_text(encoding="ascii", errors="replace")
    except OSError:
        maps = None
    return AddressLayout(user_address_space_top(maps, platform.machine()))


def is_beyond_user_space(value: int) -> bool:
    """No pointer of the program can hold ``value``: it is past the user address space."""
    return value >= host_layout().user_top


@functools.lru_cache(maxsize=8192)
def is_null_or_invalid_address(raw: str | None) -> bool:
    """True for NULL, unreadable, optimized-out or first-page addresses.

    Cached: a crawl asks this of the same few pointer texts on every stop.
    """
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


def is_valid_heap_or_data_address(addr: str | None, layout: AddressLayout | None = None) -> bool:
    """Address plausibly inside heap/.data/.bss (struct nodes, pointer tables)."""
    value = _as_int(addr)
    return value is not None and (layout or host_layout()).is_heap_or_data(value)


def is_valid_memory_buffer_address(addr: str | None, layout: AddressLayout | None = None) -> bool:
    """Address plausibly inside a primitive buffer (heap/data or the top of the stack)."""
    value = _as_int(addr)
    return value is not None and (layout or host_layout()).is_buffer(value)
