import platform

import pytest

from tracelab.heap.address_space import (
    AddressLayout,
    extract_hex_address,
    host_layout,
    is_explicit_null,
    is_null_or_invalid_address,
    is_valid_heap_or_data_address,
    is_valid_memory_buffer_address,
    user_address_space_top,
)


@pytest.mark.parametrize(
    "raw",
    [
        None,
        "",
        "0",
        "0x0",
        "0x0000",
        "NULL",
        "(nil)",
        "<optimized out>",
        "0x8",
        "0xfff",
        "0x10 <error: Cannot access memory at address 0x10>",
        "Cannot access memory at address 0x4052a0",
        "17",
    ],
)
def test_null_or_invalid(raw: str | None) -> None:
    assert is_null_or_invalid_address(raw)


@pytest.mark.parametrize("raw", ["0x1000", "0x4052a0", "0x4052a0 <pool>", "4198400"])
def test_valid_addresses_pass_guard(raw: str) -> None:
    assert not is_null_or_invalid_address(raw)


def test_extract_hex_address() -> None:
    assert extract_hex_address("0x4052A0 <pool>") == "0x4052a0"
    assert extract_hex_address("(struct Node *) 0x4052a0") == "0x4052a0"
    assert extract_hex_address("0x0") is None
    assert extract_hex_address("0x20") is None
    assert extract_hex_address(None) is None
    assert extract_hex_address("4198400") is None


def test_is_explicit_null() -> None:
    assert is_explicit_null("0x0")
    assert is_explicit_null("(nil)")
    assert is_explicit_null("NULL")
    assert is_explicit_null(None)
    assert is_explicit_null("0", is_known_pointer=True)
    assert not is_explicit_null("0")
    assert not is_explicit_null("0x8")
    assert not is_explicit_null("0x4052a0")


X86_64 = AddressLayout(1 << 47)
ARM64 = AddressLayout(1 << 48)
ARM64_39_BIT = AddressLayout(1 << 39)


def test_x86_64_windows_match_the_canonical_layout() -> None:
    assert X86_64.mapping_floor == 0x7F0000000000
    heap = "0x4052a0"
    low_text = "0x401000"
    # The topmost stack pages sit above the excluded mmap window, so stack-allocated
    # struct nodes remain crawlable while shared-library mappings are rejected.
    top_of_stack = "0x7ffffffde000"
    mmap = "0x7f12345000"
    lib = "0x7f0000001000"
    loader = "0x7ffff7fc3000"
    assert is_valid_heap_or_data_address(heap, X86_64)
    assert is_valid_memory_buffer_address(heap, X86_64)
    assert not is_valid_heap_or_data_address(low_text, X86_64)
    assert not is_valid_heap_or_data_address(lib, X86_64)
    assert not is_valid_memory_buffer_address(lib, X86_64)
    assert not is_valid_heap_or_data_address(loader, X86_64)
    assert is_valid_heap_or_data_address(top_of_stack, X86_64)
    assert is_valid_heap_or_data_address(mmap, X86_64)
    assert not is_valid_heap_or_data_address("0x0", X86_64)
    assert not is_valid_heap_or_data_address("garbage", X86_64)


@pytest.mark.parametrize(
    "layout", [X86_64, ARM64, ARM64_39_BIT], ids=["x86-64", "arm64", "arm64-39"]
)
def test_windows_follow_the_top_of_the_address_space(layout: AddressLayout) -> None:
    top = layout.user_top
    heap = "0x4212a0"  # arm64 -no-pie puts .data/brk after a 64 KiB-aligned text segment
    stack_node = hex(top - 0x21000)  # a struct in main()'s frame
    deep_stack = hex(top - 0x180000)  # below the struct allowance, inside the buffer one
    loader = hex(top - 0x8000000 - 0x3D000)  # ld.so, mapped below the 128 MiB stack gap
    lowest_mapping = hex(layout.mapping_floor)
    assert is_valid_heap_or_data_address(heap, layout)
    assert is_valid_memory_buffer_address(heap, layout)
    assert is_valid_heap_or_data_address(stack_node, layout)
    assert is_valid_memory_buffer_address(stack_node, layout)
    assert not is_valid_heap_or_data_address(deep_stack, layout)
    assert is_valid_memory_buffer_address(deep_stack, layout)
    assert not is_valid_heap_or_data_address(loader, layout)
    assert not is_valid_memory_buffer_address(loader, layout)
    assert not is_valid_heap_or_data_address(lowest_mapping, layout)
    assert is_valid_heap_or_data_address(hex(layout.mapping_floor - 0x1000), layout)


def _maps(stack: str) -> str:
    return (
        "00400000-00401000 r--p 00000000 00:2a 1234       /sandbox/workspace/s/target\n"
        "00405000-00426000 rw-p 00000000 00:00 0          [heap]\n"
        f"{stack} rw-p 00000000 00:00 0                    [stack]\n"
    )


@pytest.mark.parametrize(
    ("stack", "top"),
    [
        ("7ffffffde000-7ffffffff000", 1 << 47),  # x86-64, ASLR off
        ("7ffd3c5e1000-7ffd3c602000", 1 << 47),  # x86-64, ASLR on (the API server itself)
        ("fffffffdf000-1000000000000", 1 << 48),  # arm64 48-bit VA, ASLR off
        ("ffffd96a0000-ffffd96c1000", 1 << 48),  # arm64 48-bit VA, ASLR on
        ("7ffffdf000-8000000000", 1 << 39),  # arm64 39-bit VA
    ],
)
def test_user_top_is_read_from_the_stack_mapping(stack: str, top: int) -> None:
    assert user_address_space_top(_maps(stack), "whatever") == top


def test_user_top_falls_back_to_the_machine() -> None:
    assert user_address_space_top(None, "aarch64") == 1 << 48
    assert user_address_space_top("", "x86_64") == 1 << 47
    assert user_address_space_top("no stack mapping here", "arm64") == 1 << 48
    assert user_address_space_top(None, "riscv64") == 1 << 47


def test_host_layout_is_measured_from_this_process() -> None:
    top = host_layout().user_top
    assert top & (top - 1) == 0
    assert top >= 1 << 39
    if platform.machine() == "x86_64":
        assert top == 1 << 47
