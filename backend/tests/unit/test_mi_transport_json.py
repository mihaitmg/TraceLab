"""The transport's fast path for the extension's ``^done,json="..."`` replies."""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

import pytest

from tracelab.config import Settings
from tracelab.gdb.errors import GdbProcessError
from tracelab.gdb.mi_transport import MiTransport, decode_json_record, unescape_c_string
from tracelab.sandbox.limits import ProcessLimits

_GDB_ESCAPES = {"\\": "\\\\", '"': '\\"', "\n": "\\n", "\t": "\\t"}


def _gdb_c_string(text: str) -> str:
    """Escape ``text`` the way GDB's MI printer quotes a c-string field."""
    out = []
    for byte in text.encode("utf-8"):
        char = chr(byte)
        if char in _GDB_ESCAPES:
            out.append(_GDB_ESCAPES[char])
        elif 32 <= byte < 127:
            out.append(char)
        else:
            out.append(f"\\{byte:03o}")
    return "".join(out)


def _record(token: int, value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=True, separators=(",", ":"))
    return f'{token}^done,json="{_gdb_c_string(payload)}"'


def test_decodes_escaped_quotes_and_backslashes() -> None:
    assert decode_json_record('7^done,json="{\\"a\\":\\"x\\\\\\"y\\"}"') == (7, {"a": 'x"y'})


def test_escaped_newlines_and_tabs_round_trip() -> None:
    line = '3^done,json="[\\"a\\\\nb\\\\tc\\", 1]\\n"'
    assert decode_json_record(line) == (3, ["a\nb\tc", 1])


def test_octal_escapes_decode() -> None:
    assert decode_json_record('4^done,json="\\061\\062"') == (4, 12)


@pytest.mark.parametrize(
    ("escape", "char"),
    [
        ("r", "\r"),
        ("a", "\a"),
        ("b", "\b"),
        ("f", "\f"),
        ("v", "\v"),
        ("e", "\x1b"),
        ("n", "\n"),
        ("t", "\t"),
        ("033", "\x1b"),
    ],
)
def test_every_printchar_escape_decodes(escape: str, char: str) -> None:
    assert unescape_c_string(f'x\\{escape}y\\\\\\"') == f'x{char}y\\"'


def test_unknown_escape_is_a_process_error() -> None:
    with pytest.raises(GdbProcessError, match=r"unknown escape \\q"):
        decode_json_record('3^done,json="[1]\\q"')


def test_other_records_are_not_json_records() -> None:
    assert decode_json_record('7^done,value="1"') is None
    assert decode_json_record('7^error,msg="json"') is None
    assert decode_json_record('*stopped,reason="exited"') is None


def test_truncated_record_is_a_process_error() -> None:
    with pytest.raises(GdbProcessError):
        decode_json_record('7^done,json="{\\"a\\":1')


def test_malformed_json_is_a_process_error() -> None:
    with pytest.raises(GdbProcessError):
        decode_json_record('7^done,json="{nope"')


def _random_json(rng: random.Random, depth: int = 0) -> Any:
    choice = rng.randrange(7 if depth < 3 else 4)
    if choice == 0:
        return rng.randint(-(2**63), 2**64)
    if choice == 1:
        return "".join(
            chr(rng.choice([rng.randrange(0, 128), rng.randrange(128, 0x2FFF)]))
            for _ in range(rng.randrange(12))
        )
    if choice == 2:
        return rng.choice([True, False, None])
    if choice == 3:
        return rng.random() * 1e6
    if choice == 4:
        return [_random_json(rng, depth + 1) for _ in range(rng.randrange(5))]
    return {f'k"{i}\\': _random_json(rng, depth + 1) for i in range(rng.randrange(4))}


def test_gdb_escaped_json_round_trips() -> None:
    rng = random.Random(1515)  # noqa: S311 -- a seeded, reproducible property test
    for token in range(1, 201):
        value = _random_json(rng)
        assert decode_json_record(_record(token, value)) == (token, value)


def test_transport_stores_the_decoded_reply() -> None:
    settings = Settings(workspace_root=Path("/nonexistent"))
    transport = MiTransport(
        ["gdb"], cwd=Path("/"), limits=ProcessLimits.for_debugger(settings), poll_sec=0.001
    )
    transport._pending.append(9)
    transport._receive((_record(9, {"frames": [1, 2]}) + "\n").encode())
    result = transport._results[9]
    assert result.ok
    assert result.json == {"frames": [1, 2]}
    assert result.payload == {}
    assert 9 not in transport._pending


def test_a_malformed_reply_breaks_the_channel_for_good() -> None:
    """Lines after a bad record are lost, so waiting on later tokens must not go on."""
    settings = Settings(workspace_root=Path("/nonexistent"))
    transport = MiTransport(
        ["gdb"], cwd=Path("/"), limits=ProcessLimits.for_debugger(settings), poll_sec=0.001
    )
    transport._pending.extend([9, 10])
    with pytest.raises(GdbProcessError, match="malformed extension reply"):
        transport._receive(('9^done,json="{"\n' + _record(10, 1) + "\n").encode())
    with pytest.raises(GdbProcessError, match="channel is out of step"):
        transport.wait_result(10, timeout=1.0)


def test_a_reply_split_over_many_reads_is_decoded_once_complete() -> None:
    """A spill page (megabytes on one line) arrives in pipe-sized pieces."""
    settings = Settings(workspace_root=Path("/nonexistent"))
    transport = MiTransport(
        ["gdb"], cwd=Path("/"), limits=ProcessLimits.for_debugger(settings), poll_sec=0.001
    )
    transport._pending.extend([7, 8])
    payload = {"records": ["QUJD" * (1 << 18)]}  # a 1 MiB string
    data = (_record(7, payload) + "\r\n" + _record(8, [1]) + "\n(gdb)\n=thread-").encode()
    for at in range(0, len(data), 1 << 16):
        transport._receive(data[at : at + (1 << 16)])
    assert transport._results[7].json == payload
    assert transport._results[8].json == [1]
    transport._receive(b'created,id="1",group-id="i1"\n')  # the held partial line completes
    assert transport._threads_created == 1
