"""Private per-session working directories on the sandbox tmpfs."""

from __future__ import annotations

import logging
import os
import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

logger = logging.getLogger(__name__)


@contextmanager
def session_workspace(root: Path, prefix: str = "trace-") -> Iterator[Path]:
    """Create ``root/<prefix>XXXX`` (mode 0700) and remove it however the block exits."""
    root.mkdir(parents=True, exist_ok=True)
    path = Path(tempfile.mkdtemp(prefix=prefix, dir=root))
    os.chmod(path, 0o700)
    try:
        yield path
    finally:
        _remove(path)


def _remove(path: Path) -> None:
    """Delete a workspace the program may have made hard to delete; a failure is logged,
    never raised over the session's own outcome."""
    try:
        shutil.rmtree(path)
    except (OSError, RecursionError):  # rmtree recurses per level before Python 3.13
        try:
            _remove_locked(path)
        except OSError:
            logger.exception("could not remove the session workspace %s", path)


def _remove_locked(root: Path) -> None:
    """Delete a tree whatever its directories' modes or depth: every directory is unlocked
    and moved up to ``root`` before it is read, so no path ever grows past two levels."""
    if root.is_symlink():  # the program may have swapped its own directory
        root.unlink()
        return
    if not root.exists():
        return
    root.chmod(0o700)
    pending = [str(root)]
    while pending:
        directory = pending.pop()
        with os.scandir(directory) as entries:
            children = list(entries)
        for child in children:
            if not child.is_dir(follow_symlinks=False):
                os.unlink(child.path)
                continue
            os.chmod(child.path, 0o700)  # moving a directory needs write access to it
            moved = tempfile.mkdtemp(dir=root)
            os.rename(child.path, moved)  # replaces the empty directory just created
            pending.append(moved)
        if directory != str(root):
            os.rmdir(directory)
    root.rmdir()
