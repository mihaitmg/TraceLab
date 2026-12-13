"""The inferior's pty: bounded output, an explicit truncation marker, no fd leaks."""

from __future__ import annotations

import os
import termios

import pytest

from tracelab.gdb.inferior_tty import TRUNCATION_NOTICE, InferiorTerminal


def _write(terminal: InferiorTerminal, data: bytes) -> None:
    fd = os.open(terminal.path, os.O_WRONLY | os.O_NOCTTY)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)


def _open_fds() -> set[str]:
    return set(os.listdir("/proc/self/fd"))


def test_output_cut_inside_one_chunk_is_marked_truncated() -> None:
    terminal = InferiorTerminal(4)
    try:
        _write(terminal, b"abcdefgh")
        assert terminal.take() == "abcd" + TRUNCATION_NOTICE
        _write(terminal, b"more")
        assert terminal.take() == ""  # the notice is written once
    finally:
        terminal.close()


def test_output_exactly_at_the_budget_is_not_truncated() -> None:
    terminal = InferiorTerminal(4)
    try:
        _write(terminal, b"abcd")
        assert terminal.take() == "abcd"
    finally:
        terminal.close()


def test_a_character_cut_by_the_budget_is_replaced_before_the_notice() -> None:
    terminal = InferiorTerminal(2)
    try:
        _write(terminal, "aé!".encode())  # b"a\xc3\xa9!": the budget splits the é
        assert terminal.take() == "a�" + TRUNCATION_NOTICE
    finally:
        terminal.close()


def test_an_incomplete_character_is_flushed_once_the_program_is_done() -> None:
    terminal = InferiorTerminal(1 << 10)
    try:
        _write(terminal, b"ok\xc3")
        assert terminal.take() == "ok"  # the character may still complete
        assert terminal.take(final=True) == "�"
    finally:
        terminal.close()


def test_a_failed_terminal_setup_closes_the_pty(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_: object) -> None:
        raise termios.error("tcsetattr failed")

    before = _open_fds()
    monkeypatch.setattr(termios, "tcsetattr", broken)
    with pytest.raises(termios.error):
        InferiorTerminal(16)
    assert _open_fds() == before
