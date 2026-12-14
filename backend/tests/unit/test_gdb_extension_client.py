"""The backend's typed client for the extension: replies are validated, never defaulted."""

from __future__ import annotations

import base64
import json
from typing import Any, cast

import pytest

from tracelab.dwarf.symbols import DwarfSymbolLines
from tracelab.gdb.errors import GdbProcessError
from tracelab.gdb.extension import (
    SPILL_PAGE_BYTES,
    CrawlRoot,
    ExtensionCommandError,
    GdbExtension,
    RawBlock,
)
from tracelab.gdb.mi_transport import MiResult
from tracelab.gdb.session import GdbSession
from tracelab.heap.journal import RECORD_SIZE


class ScriptedSession:
    def __init__(self, reply: Any) -> None:
        self.reply = reply
        self.sent: list[str] = []

    def command(self, command: str) -> MiResult:
        self.sent.append(command)
        return MiResult(1, "done", {}, json=self.reply)


def _client(reply: Any) -> GdbExtension:
    return GdbExtension(cast(GdbSession, ScriptedSession(reply)))


def test_a_truncated_stack_is_an_error_not_a_shorter_stack() -> None:
    client = _client({"frames": [], "truncated": True})
    with pytest.raises(GdbProcessError, match="deeper than 64 frames"):
        client.frames("main.c", 64)


def test_frames_need_a_truncation_flag() -> None:
    with pytest.raises(GdbProcessError, match="truncated"):
        _client({"frames": []}).frames("main.c", 64)


def test_crawl_blocks_pair_texts_with_their_layout() -> None:
    client = _client(
        {
            "layouts": {"struct Node": ["key", "next"]},
            "blocks": [[0x2000, "struct Node", ["1", "0x0"]], [0x3000, "struct Node", None]],
            "truncated": False,
        }
    )
    reply = client.crawl([CrawlRoot(0x2000, "struct Node")], skip=(), max_nodes=8, low_guard=0)
    assert reply.blocks == (
        RawBlock(0x2000, "struct Node", {"key": "1", "next": "0x0"}),
        RawBlock(0x3000, "struct Node", None),
    )


def test_unnamed_members_keep_one_text_each() -> None:
    client = _client(
        {
            "layouts": {"struct Cell": ["", "n", ""]},
            "blocks": [[0x2000, "struct Cell", ["{a = 1}", "7", "{b = 2}"]]],
        }
    )
    reply = client.crawl([CrawlRoot(0x2000, "struct Cell")], skip=(), max_nodes=8, low_guard=0)
    assert reply.blocks[0].fields == {
        "<anonymous 1>": "{a = 1}",
        "n": "7",
        "<anonymous 2>": "{b = 2}",
    }


@pytest.mark.parametrize(
    "blocks",
    [
        [[0x2000, "struct Node", ["1"]]],  # fewer texts than names
        [[0x2000, "struct Other", ["1", "2"]]],  # no layout for the type
        [[0x2000, "struct Node", ["1", 2]]],  # a text that is not a string
        [["0x2000", "struct Node", None]],  # an address that is not an integer
        [[0x2000, "struct Node"]],  # not a triple
    ],
)
def test_malformed_crawl_blocks_are_errors(blocks: list[Any]) -> None:
    client = _client({"layouts": {"struct Node": ["key", "next"]}, "blocks": blocks})
    with pytest.raises(GdbProcessError, match="malformed"):
        client.crawl([], skip=(), max_nodes=8, low_guard=0)


class _FailingSymbols:
    def __init__(self, error: Exception) -> None:
        self.error = error

    def symbols(self) -> tuple[str, dict[str, tuple[int, bool]]]:
        raise self.error


class _SymbolsSession:
    def __init__(self, error: Exception) -> None:
        self.extension = _FailingSymbols(error)


def test_a_rejected_symbols_query_is_a_lookup_miss() -> None:
    session = _SymbolsSession(ExtensionCommandError("-tracelab-symbols failed: No stack."))
    with pytest.raises(LookupError):
        DwarfSymbolLines(cast(GdbSession, session))("main")


def test_a_broken_channel_is_not_a_lookup_miss() -> None:
    session = _SymbolsSession(GdbProcessError("gdb exited unexpectedly"))
    with pytest.raises(GdbProcessError):
        DwarfSymbolLines(cast(GdbSession, session))("main")


def _spill_page(capacity: int) -> int:
    lap = base64.b64encode(bytes(RECORD_SIZE)).decode("ascii")
    session = ScriptedSession({"armed": True, "laps": 1, "records": [lap], "error": None})
    client = GdbExtension(cast(GdbSession, session))
    assert client.journal_arm(capacity, max_records=1 << 22)
    client.journal_spill(0)
    _, _, arguments = session.sent[-1].partition(" ")
    page: int = json.loads(json.loads(arguments))["max_laps"]
    return page


@pytest.mark.parametrize("capacity", [64, 4096, 65536, 1 << 20])
def test_a_spill_page_stays_within_its_byte_budget_at_any_capacity(capacity: int) -> None:
    # One reply is parsed under the per-command timeout: its size must not grow with laps.
    page = _spill_page(capacity)
    lap_bytes = capacity * RECORD_SIZE
    assert page >= 1
    assert page == 1 or page * lap_bytes <= SPILL_PAGE_BYTES
    assert (page + 1) * lap_bytes > SPILL_PAGE_BYTES
