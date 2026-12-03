import pytest

from tracelab.heap.address_space import (
    extract_hex_address,
    is_explicit_null,
    is_null_or_invalid_address,
    is_valid_heap_or_data_address,
    is_valid_memory_buffer_address,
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


def test_heap_and_buffer_windows() -> None:
    heap = "0x4052a0"
    low_text = "0x401000"
    # The topmost stack pages sit above the excluded mmap window, so stack-allocated
    # struct nodes remain crawlable while shared-library mappings are rejected.
    top_of_stack = "0x7ffffffde000"
    mmap = "0x7f12345000"
    lib = "0x7f0000001000"
    assert is_valid_heap_or_data_address(heap)
    assert is_valid_memory_buffer_address(heap)
    assert not is_valid_heap_or_data_address(low_text)
    assert not is_valid_heap_or_data_address(lib)
    assert not is_valid_memory_buffer_address(lib)
    assert is_valid_heap_or_data_address(top_of_stack)
    assert is_valid_heap_or_data_address(mmap)
    assert not is_valid_heap_or_data_address("0x0")
    assert not is_valid_heap_or_data_address("garbage")
