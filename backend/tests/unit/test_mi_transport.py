"""MI notifications the transport folds into session state (no gdb process needed)."""

from __future__ import annotations

from pathlib import Path

from tracelab.config import Settings
from tracelab.gdb.mi_transport import MiTransport
from tracelab.sandbox.limits import ProcessLimits


def _transport() -> MiTransport:
    settings = Settings(workspace_root=Path("/nonexistent"))
    return MiTransport(
        ["gdb"], cwd=Path("/"), limits=ProcessLimits.for_debugger(settings), poll_sec=0.001
    )


def _feed(transport: MiTransport, *lines: str) -> None:
    transport._buffer = ("\n".join(lines) + "\n").encode()
    transport._dispatch_lines()


def test_thread_group_start_records_the_inferior_pid() -> None:
    transport = _transport()
    _feed(transport, '=thread-group-started,id="i1",pid="4242"')
    assert transport.inferior_pid == 4242


def test_only_a_second_thread_counts_as_spawned() -> None:
    transport = _transport()
    _feed(transport, '=thread-created,id="1",group-id="i1"')
    assert not transport.threads_spawned
    _feed(transport, '=thread-created,id="2",group-id="i1"', '=thread-exited,id="2",group-id="i1"')
    assert transport.threads_spawned
