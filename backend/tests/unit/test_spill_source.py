"""The engine's journal spill source: every failure is a corrupt journal, never an abort.

The journal header lives in memory the traced program can write, so a lap counter that
moves without a real spill must not end the whole trace.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import cast

import pytest

from tracelab.gdb.extension import ExtensionCommandError, JournalSpill
from tracelab.gdb.session import GdbSession
from tracelab.heap.journal import SpillError
from tracelab.trace.engine import _spill_source


class FakeExtension:
    def __init__(self, reply: JournalSpill | Exception) -> None:
        self.reply = reply
        self.calls: list[int] = []

    def journal_spill(self, from_lap: int) -> JournalSpill:
        self.calls.append(from_lap)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def _session(
    reply: JournalSpill | Exception, *, armed: bool = True
) -> tuple[GdbSession, FakeExtension]:
    extension = FakeExtension(reply)
    return cast(GdbSession, SimpleNamespace(journal_armed=armed, extension=extension)), extension


def test_spilled_laps_are_returned() -> None:
    session, extension = _session(JournalSpill((b"lap",), None))
    assert _spill_source(session)(2) == (b"lap",)
    assert extension.calls == [2]


def test_an_extension_error_is_a_spill_error() -> None:
    session, _ = _session(JournalSpill((), "lap 0 is not held"))
    with pytest.raises(SpillError, match="lap 0 is not held"):
        _spill_source(session)(0)


def test_a_rejected_spill_command_is_a_spill_error() -> None:
    session, _ = _session(ExtensionCommandError("-tracelab-journal-spill failed: not armed"))
    with pytest.raises(SpillError, match="not armed"):
        _spill_source(session)(0)


def test_an_unarmed_journal_never_asks_the_extension() -> None:
    session, extension = _session(JournalSpill((b"lap",), None), armed=False)
    with pytest.raises(SpillError, match="not armed"):
        _spill_source(session)(0)
    assert extension.calls == []
