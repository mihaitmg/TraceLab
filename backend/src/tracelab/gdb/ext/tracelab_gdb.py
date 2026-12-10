"""TraceLab's in-GDB extension: read-only MI commands answering with one JSON string.

GDB ``source``s this file at session start (auto-load stays off). Each command is a
``gdb.MICommand`` replying ``^done,json="<JSON>"``; the backend's transport decodes that
string directly. The extension only reads typed memory and frames: it never evaluates
text, never selects a frame (the backend's frame-0 invariant) and never resumes the
inferior. Every command is bounded so untrusted program data cannot make it loop.

Stdlib and ``gdb`` only; runs on GDB >= 13 with Python >= 3.10.
"""

from __future__ import annotations

import json
import sys
from typing import Any

import gdb

PROTOCOL = 1


def _reply(payload: object) -> dict[str, object]:
    return {"json": json.dumps(payload, ensure_ascii=True, separators=(",", ":"))}


def _pointer_size() -> int:
    return int(gdb.lookup_type("void").pointer().sizeof)


class _Hello(gdb.MICommand):
    """``-tracelab-hello``: the protocol number and the target's word layout."""

    def __init__(self) -> None:
        super().__init__("-tracelab-hello")

    def invoke(self, arguments: list[str]) -> dict[str, object] | None:
        info: dict[str, Any] = {
            "protocol": PROTOCOL,
            "gdb_version": str(gdb.VERSION),
            "python_version": ".".join(str(part) for part in sys.version_info[:3]),
            "pointer_size": _pointer_size(),
            "little_endian": sys.byteorder == "little",
        }
        return _reply(info)


_Hello()
