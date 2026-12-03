"""A private pseudo-terminal for the traced program.

Giving the inferior its own pty instead of gdb's stdio keeps program output out
of the MI stream (an unterminated ``printf`` could otherwise glue itself onto an
MI record) and makes libc line-buffer stdout, so output appears step by step.
"""

from __future__ import annotations

import codecs
import contextlib
import os
import termios

TRUNCATION_NOTICE = "\n[output truncated]\n"


class InferiorTerminal:
    def __init__(self, max_bytes: int) -> None:
        self._master, self._slave = os.openpty()
        attrs = termios.tcgetattr(self._slave)
        attrs[1] &= ~termios.OPOST  # no \n -> \r\n translation
        attrs[3] &= ~termios.ECHO
        termios.tcsetattr(self._slave, termios.TCSANOW, attrs)
        os.set_blocking(self._master, False)
        self.path = os.ttyname(self._slave)
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._pending: list[str] = []
        self._budget = max_bytes
        self._truncated = False
        self._closed = False

    @property
    def fd(self) -> int:
        return self._master

    def drain(self) -> None:
        """Read everything currently buffered in the pty (non-blocking)."""
        while not self._closed:
            try:
                chunk = os.read(self._master, 1 << 16)
            except (BlockingIOError, OSError):
                return
            if not chunk:
                return
            if self._budget <= 0:
                if not self._truncated:
                    self._pending.append(TRUNCATION_NOTICE)
                    self._truncated = True
                continue
            chunk = chunk[: self._budget]
            self._budget -= len(chunk)
            self._pending.append(self._decoder.decode(chunk))

    def take(self) -> str:
        """Output produced since the previous call."""
        self.drain()
        text = "".join(self._pending)
        self._pending.clear()
        return text

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for fd in (self._master, self._slave):
            with contextlib.suppress(OSError):
                os.close(fd)
