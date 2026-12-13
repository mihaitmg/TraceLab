"""Text captured from sandboxed tools: read with a byte cap, shown without sandbox paths."""

from __future__ import annotations

from pathlib import Path
from typing import IO

TRUNCATION_MARKER = "\n[output truncated]"


def capped_text(handle: IO[bytes], limit: int) -> str:
    """At most ``limit`` bytes from ``handle`` as text, marking any truncation."""
    data = handle.read(limit + 1)
    text = data[:limit].decode("utf-8", errors="replace")
    return text + TRUNCATION_MARKER if len(data) > limit else text


def read_capped(path: Path, limit: int) -> str:
    """:func:`capped_text` of a file; one that cannot be read is empty."""
    try:
        with path.open("rb") as handle:
            return capped_text(handle, limit)
    except OSError:
        return ""


def strip_workdir(text: str, workdir: Path) -> str:
    """``text`` with paths inside ``workdir`` made relative and ``workdir`` itself as ``.``."""
    return text.replace(f"{workdir}/", "").replace(str(workdir), ".")
