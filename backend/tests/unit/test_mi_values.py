import pytest

from tracelab.gdb.mi_values import (
    INFINITY_SYMBOL,
    format_scalar_val,
    is_infinity_like,
    parse_gdb_array,
    parse_gdb_struct_body,
    parse_scalar,
    split_top_level,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("42", 42),
        ("-7", -7),
        ("  13  ", 13),
        ("3.5", 3.5),
        ("1e3", 1000.0),
        ("65 'A'", 65),
        ("44 ','", 44),
        ("123 '{'", 123),
        ("0x4052A0", "0x4052a0"),
        ("0x4052a0 <node_pool>", "0x4052a0"),
        ("0x0", "0x0"),
        ("true", "true"),
        ("<optimized out>", "<optimized out>"),
        ("", ""),
        ("12abc", "12abc"),
    ],
)
def test_parse_scalar(raw: str, expected: object) -> None:
    assert parse_scalar(raw) == expected


@pytest.mark.parametrize("raw", ["1e+400", "-1.18973149535723176502e+4932", "inf", "-nan(0x8)"])
def test_a_number_no_double_can_hold_stays_text(raw: str) -> None:
    """``long double`` reaches past ``DBL_MAX``; the digits say more than an infinity."""
    assert parse_scalar(raw) == raw


def test_infinity_sentinels() -> None:
    assert is_infinity_like(2147483647)
    assert is_infinity_like(0x3F3F3F3F)
    assert is_infinity_like(1_000_000_000)
    assert not is_infinity_like(42)
    assert not is_infinity_like(True)
    assert not is_infinity_like(1e12)
    assert format_scalar_val(2147483647) == INFINITY_SYMBOL
    assert format_scalar_val(5) == 5
    assert format_scalar_val("x") == "x"


def test_split_top_level_is_quote_and_brace_aware() -> None:
    assert split_top_level("1, 2, 3") == ["1", "2", "3"]
    assert split_top_level("a = 1, b = {1, 2}, c = 3") == ["a = 1", "b = {1, 2}", "c = 3"]
    assert split_top_level("c = 44 ',', d = 123 '{', e = 125 '}'") == [
        "c = 44 ','",
        "d = 123 '{'",
        "e = 125 '}'",
    ]
    assert split_top_level(r"s = 0x402010 " + '"a,\\"b"' + r", t = 39 '\''") == [
        's = 0x402010 "a,\\"b"',
        r"t = 39 '\''",
    ]
    assert split_top_level('name = "x, {y}", n = 2') == ['name = "x, {y}"', "n = 2"]


def test_parse_gdb_array_flat_and_repeats() -> None:
    assert parse_gdb_array("{1, 2, 3}") == [1, 2, 3]
    assert parse_gdb_array("{7, 0 <repeats 4 times>, 9}") == [7, 0, 0, 0, 0, 9]
    assert parse_gdb_array("{0 <repeats 300 times>}", max_elems=5) == [0] * 5
    assert parse_gdb_array("{1, 2, 3, 4}", max_elems=2) == [1, 2]
    assert parse_gdb_array("{}") == []
    assert parse_gdb_array("not an array") == []
    assert parse_gdb_array("{1, 2}", max_elems=0) == []


def test_parse_gdb_array_keeps_nested_aggregates_raw() -> None:
    rows = parse_gdb_array("{{1, 2}, {3, 4}, {0, 0} <repeats 2 times>}")
    assert rows == ["{1, 2}", "{3, 4}", "{0, 0}", "{0, 0}"]
    structs = parse_gdb_array("{{key = 1, tag = 44 ','}, {key = 2, tag = 123 '{'}}")
    assert structs == ["{key = 1, tag = 44 ','}", "{key = 2, tag = 123 '{'}"]


def test_parse_gdb_struct_body() -> None:
    body = parse_gdb_struct_body("{key = 3, next = 0x0, tag = 44 ',', adj = {1, 2}}")
    assert body == {"key": "3", "next": "0x0", "tag": "44 ','", "adj": "{1, 2}"}
    assert parse_gdb_struct_body("garbage") == {}
    assert parse_gdb_struct_body("{a = 1, {b = 2, c = 3}, d = 4, {e = 5}}") == {
        "a": "1",
        "<anonymous 1>": "{b = 2, c = 3}",
        "d": "4",
        "<anonymous 2>": "{e = 5}",
    }
    assert parse_gdb_struct_body("{}") == {}
