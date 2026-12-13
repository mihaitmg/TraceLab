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
        try:
            attrs = termios.tcgetattr(self._slave)
            attrs[1] &= ~termios.OPOST  # no \n -> \r\n translation
            attrs[3] &= ~termios.ECHO
            termios.tcsetattr(self._slave, termios.TCSANOW, attrs)
            os.set_blocking(self._master, False)
            self.path = os.ttyname(self._slave)
        except BaseException:
            for fd in (self._master, self._slave):
                with contextlib.suppress(OSError):
                    os.close(fd)
            raise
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
            if self._truncated:
                continue  # read and drop, so the program never blocks on a full pty
            kept = chunk[: self._budget]
            self._budget -= len(kept)
            if len(kept) < len(chunk):
                # A character cut by the budget decodes to U+FFFD before the notice.
                self._pending.append(self._decoder.decode(kept, final=True))
                self._pending.append(TRUNCATION_NOTICE)
                self._truncated = True
            else:
                self._pending.append(self._decoder.decode(kept))

    def take(self, *, final: bool = False) -> str:
        """Output produced since the previous call. ``final``: the program is done, so an
        incomplete trailing character is flushed (as U+FFFD) instead of held back."""
        self.drain()
        if final and not self._truncated:
            self._pending.append(self._decoder.decode(b"", final=True))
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
