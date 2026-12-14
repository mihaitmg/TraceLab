"""Private per-session working directories on the sandbox tmpfs."""

from __future__ import annotations

import logging
import os
import secrets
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
    and moved up to ``root`` before it is read, so no path ever grows past two levels.

    It creates nothing, since the program may have used the last inode, and goes on past an
    entry it cannot remove; the first such failure is raised at the end.
    """
    if root.is_symlink():  # the program may have swapped its own directory
        root.unlink()
        return
    if not root.exists():
        return
    root.chmod(0o700)
    failures: list[OSError] = []
    prefix = secrets.token_hex(8)  # no name the program could have taken
    moved = 0
    pending = [str(root)]
    emptied: list[str] = []
    while pending:
        directory = pending.pop()
        emptied.append(directory)
        try:
            with os.scandir(directory) as entries:
                children = list(entries)
        except OSError as exc:
            failures.append(exc)
            continue
        for child in children:
            try:
                if not child.is_dir(follow_symlinks=False):
                    os.unlink(child.path)
                    continue
                os.chmod(child.path, 0o700)  # moving a directory needs write access to it
                target = str(root / f"{prefix}-{moved}")
                os.rename(child.path, target)
            except OSError as exc:
                failures.append(exc)
            else:
                moved += 1
                pending.append(target)
    for directory in reversed(emptied):  # the root, listed first, goes last
        try:
            os.rmdir(directory)
        except OSError as exc:
            failures.append(exc)
    if failures and root.exists():
        raise failures[0]
