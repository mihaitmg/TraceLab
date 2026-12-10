"""The in-GDB Python extension, shipped as a plain file GDB ``source``s.

``tracelab_gdb.py`` runs inside GDB's embedded interpreter and imports GDB's ``gdb``
module, so the backend never imports it: it only needs the file's path and the protocol
number the extension's handshake must report.
"""

from __future__ import annotations

from importlib.resources import as_file, files
from pathlib import Path

PROTOCOL = 1
"""Bumped whenever a command's arguments or reply shape change."""


def _extension_path() -> Path:
    resource = files(__package__) / "tracelab_gdb.py"
    with as_file(resource) as path:
        return Path(path).resolve()


EXTENSION_PATH: Path = _extension_path()
