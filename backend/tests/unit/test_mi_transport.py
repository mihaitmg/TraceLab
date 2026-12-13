"""MI notifications the transport folds into session state, and its write path."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from tracelab.config import Settings
from tracelab.gdb.errors import TraceCancelled, TraceTimeout
from tracelab.gdb.mi_transport import MiTransport
from tracelab.sandbox.limits import ProcessLimits


def _transport() -> MiTransport:
    settings = Settings(workspace_root=Path("/nonexistent"))
    return MiTransport(
        ["gdb"], cwd=Path("/"), limits=ProcessLimits.for_debugger(settings), poll_sec=0.001
    )


def _feed(transport: MiTransport, *lines: str) -> None:
    transport._receive(("\n".join(lines) + "\n").encode())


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


def _deaf_child(guard: object = None) -> MiTransport:
    """A child that never reads its stdin nor writes its stdout, as a wedged gdb."""
    sleep = shutil.which("sleep")
    assert sleep is not None
    transport = MiTransport([sleep, "30"], cwd=Path("/"), poll_sec=0.001, guard=guard)  # type: ignore[arg-type]
    transport.start()
    return transport


_FLOOD = ["-data-evaluate-expression " + "x" * 1000] * 512  # far past a pipe's buffer


def test_a_write_to_a_full_pipe_honours_cancellation() -> None:
    def cancelled() -> None:
        raise TraceCancelled("trace cancelled by client")

    transport = _deaf_child(cancelled)
    try:
        with pytest.raises(TraceCancelled):
            transport.send_many(_FLOOD, timeout=30.0)
    finally:
        transport.close()


def test_a_write_to_a_full_pipe_times_out() -> None:
    transport = _deaf_child()
    try:
        with pytest.raises(TraceTimeout, match="stopped reading"):
            transport.send_many(_FLOOD, timeout=0.05)
    finally:
        transport.close()
