"""The in-GDB Python extension, shipped as a plain file GDB ``source``s.

``tracelab_gdb.py`` runs inside GDB's embedded interpreter and imports GDB's ``gdb``
module, so the backend never imports it: it only needs the file's path and the protocol
number the extension's handshake must report.
"""

from __future__ import annotations

from pathlib import Path

PROTOCOL = 1
"""Bumped whenever a command's arguments or reply shape change."""


EXTENSION_PATH: Path = Path(__file__).resolve().with_name("tracelab_gdb.py")
"""The package is installed as plain files (a venv, ``/opt/venv`` in the image), so the
extension's path is stable for the process's lifetime; GDB ``source``s it by path."""

if not EXTENSION_PATH.is_file():
    raise ImportError(f"the GDB extension is missing from the package: {EXTENSION_PATH}")
