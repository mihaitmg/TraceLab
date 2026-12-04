"""Private per-session working directories on the sandbox tmpfs."""

from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def session_workspace(root: Path, prefix: str = "trace-") -> Iterator[Path]:
    """Create ``root/<prefix>XXXX`` (mode 0700) and remove it however the block exits."""
    root.mkdir(parents=True, exist_ok=True)
    path = Path(tempfile.mkdtemp(prefix=prefix, dir=root))
    os.chmod(path, 0o700)
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)
