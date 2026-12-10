from __future__ import annotations

from typing import Any, cast

from tracelab.gdb.line_table import LineTable, load_line_table
from tracelab.gdb.mi_transport import MiResult
from tracelab.gdb.session import GdbSession

PAYLOAD = {
    "lines": [
        {"pc": "0x401150", "line": "6"},
        {"pc": "0x401136", "line": "5"},
        {"pc": "0x401170", "line": "0"},
    ]
}


def test_return_address_maps_to_call_line() -> None:
    table = LineTable.parse(PAYLOAD)
    assert table.line_for_return_address(0x401155) == 6
    assert table.line_for_return_address(0x401150) == 5  # caller - 1 is still line 5
    assert table.line_for_return_address(0x401137) == 5
    assert table.line_for_return_address(0x401136) is None  # before the first entry
    assert table.line_for_return_address(0x401200) is None  # past the end of the text
    assert table.line_for_return_address(0) is None


def test_pointer_authentication_bits_are_ignored() -> None:
    table = LineTable.parse(PAYLOAD)
    signed = (0x2A5F << 48) | 0x401155
    assert table.line_for_return_address(signed) == 6


def test_malformed_entries_are_skipped() -> None:
    table = LineTable.parse({"lines": [{"pc": "junk", "line": "3"}, "x", {"line": "4"}]})
    assert table.line_for_return_address(0x401000) is None
    assert LineTable.parse({}).line_for_return_address(0x401000) is None


class _FakeSession:
    def __init__(self, result: MiResult) -> None:
        self.result = result
        self.sent: list[str] = []

    def command(self, command: str) -> MiResult:
        self.sent.append(command)
        return self.result


def test_load_line_table_sends_one_command_and_tolerates_errors() -> None:
    ok = _FakeSession(MiResult(1, "done", cast(dict[str, Any], PAYLOAD)))
    table = load_line_table(cast(GdbSession, ok), "target.c")
    assert ok.sent == ["-symbol-list-lines target.c"]
    assert table.line_for_return_address(0x401155) == 6
    failed = _FakeSession(MiResult(1, "error", {"msg": "No such file"}))
    assert load_line_table(cast(GdbSession, failed), "target.c").line_for_return_address(1) is None
