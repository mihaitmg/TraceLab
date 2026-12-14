"""Session workspaces disappear whatever the traced program did to them."""

from __future__ import annotations

import errno
import os
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Never

import pytest

from tracelab.sandbox.workspace import session_workspace


def _locked_child(mode: int, *, filled: bool) -> Callable[[Path], None]:
    def arrange(workdir: Path) -> None:
        child = workdir / "locked"
        (child / "nested").mkdir(parents=True)
        if filled:
            (child / "nested" / "data").write_bytes(b"x")
        else:
            (child / "nested").rmdir()
        child.chmod(mode)

    return arrange


def _locked_itself(workdir: Path) -> None:
    (workdir / "data").write_bytes(b"x")
    workdir.chmod(0)


@pytest.mark.parametrize(
    "arrange",
    [
        pytest.param(_locked_child(0, filled=True), id="mode 000"),
        pytest.param(_locked_child(0, filled=False), id="mode 000, empty"),
        pytest.param(_locked_child(0o500, filled=True), id="mode 500"),
        pytest.param(_locked_child(0o600, filled=True), id="mode 600"),
        pytest.param(_locked_itself, id="the workspace itself"),
    ],
)
def test_locked_directories_are_removed(tmp_path: Path, arrange: Callable[[Path], None]) -> None:
    with session_workspace(tmp_path) as workdir:
        arrange(workdir)
    assert list(tmp_path.iterdir()) == []


def test_directories_nested_past_the_recursion_and_path_limits_are_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def recursive_rmtree(*_: object, **__: object) -> Never:
        raise RecursionError("maximum recursion depth exceeded")  # what Python 3.12 does

    monkeypatch.setattr(shutil, "rmtree", recursive_rmtree)
    with session_workspace(tmp_path) as workdir:
        (workdir / "data").write_bytes(b"x")
        monkeypatch.chdir(workdir)
        for _ in range(3000):  # 6,000 characters deep: past PATH_MAX
            os.mkdir("d")
            os.chdir("d")
        monkeypatch.undo()  # also leaves the directory about to be removed
        monkeypatch.setattr(shutil, "rmtree", recursive_rmtree)
    assert list(tmp_path.iterdir()) == []


def test_removal_never_follows_a_symlink(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "data").write_bytes(b"x")
    outside.chmod(0o500)
    root = tmp_path / "root"
    with session_workspace(root) as workdir:
        _locked_child(0, filled=True)(workdir)
        (workdir / "link").symlink_to(outside)
        (workdir / "loop").symlink_to(workdir)
    assert list(root.iterdir()) == []
    assert outside.stat().st_mode & 0o777 == 0o500
    assert (outside / "data").read_bytes() == b"x"
    outside.chmod(0o700)


def test_a_workspace_that_cannot_be_removed_is_logged_not_raised(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def refuse(*_: object, **__: object) -> Never:
        raise PermissionError("refused")

    with session_workspace(tmp_path) as workdir:
        (workdir / "data").write_bytes(b"x")
        monkeypatch.setattr(shutil, "rmtree", refuse)
        monkeypatch.setattr(os, "unlink", refuse)
    assert workdir.exists()
    assert str(workdir) in caplog.text


def test_a_workspace_already_gone_is_not_an_error(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with session_workspace(tmp_path) as workdir:
        workdir.rmdir()
    assert caplog.text == ""


def test_a_workspace_swapped_for_a_symlink_only_loses_the_link(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "data").write_bytes(b"x")
    root = tmp_path / "root"
    with session_workspace(root) as workdir:
        workdir.rmdir()
        workdir.symlink_to(outside)
    assert list(root.iterdir()) == []
    assert (outside / "data").read_bytes() == b"x"


def test_a_file_vanishing_during_the_removal_does_not_end_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def interrupted(*_: object, **__: object) -> Never:
        raise FileNotFoundError("deleted by a process that outlived the session")

    with session_workspace(tmp_path) as workdir:
        (workdir / "data").write_bytes(b"x")
        monkeypatch.setattr(shutil, "rmtree", interrupted)
    assert list(tmp_path.iterdir()) == []


def test_a_full_filesystem_does_not_stop_the_removal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No inode may be left to create anything with until the program's files are gone."""

    def full(*_: object, **__: object) -> Never:
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

    with session_workspace(tmp_path) as workdir:
        for i in range(20):
            (workdir / f"data{i}").write_bytes(b"x")
        _locked_child(0, filled=True)(workdir)
        monkeypatch.setattr(os, "mkdir", full)
        monkeypatch.setattr(os, "open", _refusing_to_create(full))
    assert list(tmp_path.iterdir()) == []


def _refusing_to_create(full: Callable[..., Never]) -> Callable[..., int]:
    real_open = os.open

    def guarded(path: str, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        if flags & os.O_CREAT:
            full()
        return real_open(path, flags, mode, dir_fd=dir_fd)

    return guarded


def test_one_entry_that_cannot_be_removed_does_not_keep_the_others(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    real_unlink = os.unlink

    def refuse_one(path: str, **kwargs: int) -> None:
        if os.path.basename(path) == "stuck":
            raise PermissionError("refused")
        real_unlink(path, **kwargs)

    with session_workspace(tmp_path) as workdir:
        _locked_child(0, filled=True)(workdir)
        for name in ("a", "stuck", "z"):
            (workdir / name).write_bytes(b"x")
        monkeypatch.setattr(os, "unlink", refuse_one)
    assert [entry.name for entry in workdir.iterdir()] == ["stuck"]
    assert "refused" in caplog.text
