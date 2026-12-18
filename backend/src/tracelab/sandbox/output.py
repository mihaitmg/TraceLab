"""Text captured from sandboxed tools: read with a byte cap, shown without sandbox paths."""

from __future__ import annotations

from pathlib import Path

TRUNCATION_MARKER = "\n[output truncated]"


def read_capped(path: Path, limit: int) -> str:
    """At most ``limit`` bytes of ``path`` as text, marking any truncation; a file that
    cannot be read is empty."""
    try:
        with path.open("rb") as handle:
            data = handle.read(limit + 1)
    except OSError:
        return ""
    text = data[:limit].decode("utf-8", errors="replace")
    return text + TRUNCATION_MARKER if len(data) > limit else text


class HeadTail:
    """The first and last bytes of a stream of any length, at most ``limit`` in all."""

    def __init__(self, limit: int) -> None:
        self._head_limit = limit // 2
        self._tail_limit = limit - self._head_limit
        self._head = bytearray()
        self._tail = bytearray()
        self._total = 0

    @property
    def held(self) -> int:
        """Bytes in memory: never more than twice the limit between two feeds."""
        return len(self._head) + len(self._tail)

    def feed(self, data: bytes) -> None:
        self._total += len(data)
        room = self._head_limit - len(self._head)
        self._head += data[:room]
        self._tail += data[room:]
        if len(self._tail) > 2 * self._tail_limit:  # not on every feed: trimming moves bytes
            del self._tail[: len(self._tail) - self._tail_limit]

    def text(self) -> str:
        """The stream as text; past the limit, :data:`TRUNCATION_MARKER` stands for the
        middle, cut at whole lines (whole words in a line longer than the limit) so that
        no path or character is left in part."""
        if self._total <= self._head_limit + self._tail_limit:
            return (self._head + self._tail).decode("utf-8", errors="replace")
        head = _whole_head(bytes(self._head))
        tail = _whole_tail(bytes(self._tail[-self._tail_limit :]))
        kept = [part.decode("utf-8", errors="replace") for part in (head, tail)]
        return f"{kept[0]}{TRUNCATION_MARKER}\n{kept[1]}"


_CUTS = (b"\n", b" \t\n\r\v\f")
"""Where a cut may fall: at a line break, else at any whitespace (never inside a path or
a multi-byte character)."""


def _whole_head(data: bytes) -> bytes:
    """``data`` before its last cut, or nothing when it has none. A line break that keeps
    nothing (at the very start) is no cut: whitespace is tried instead."""
    for cuts in _CUTS:
        end = max(data.rfind(byte) for byte in cuts)
        if end > 0:
            return data[:end]
    return b""


def _whole_tail(data: bytes) -> bytes:
    """``data`` after its first cut, or nothing when it has none. A line break that keeps
    nothing (at the very end) is no cut: whitespace is tried instead."""
    for cuts in _CUTS:
        starts = [i for i in (data.find(byte) for byte in cuts) if i >= 0]
        if starts and (start := min(starts)) + 1 < len(data):
            return data[start + 1 :]
    return b""


def strip_workdir(text: str, workdir: Path) -> str:
    """``text`` with paths inside ``workdir`` made relative and ``workdir`` itself as ``.``."""
    return text.replace(f"{workdir}/", "").replace(str(workdir), ".")
