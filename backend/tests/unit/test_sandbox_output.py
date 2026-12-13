"""Capped reads and path hygiene shared by gcc and Valgrind output."""

from __future__ import annotations

from pathlib import Path

from tracelab.sandbox.output import TRUNCATION_MARKER, read_capped, strip_workdir


def test_read_capped_marks_truncation(tmp_path: Path) -> None:
    path = tmp_path / "out.txt"
    path.write_bytes(b"abcdef")
    assert read_capped(path, 10) == "abcdef"
    assert read_capped(path, 6) == "abcdef"
    assert read_capped(path, 3) == "abc" + TRUNCATION_MARKER
    assert read_capped(tmp_path / "missing", 3) == ""
    path.write_bytes(b"\xff\xfeok")
    assert read_capped(path, 10).endswith("ok")


def test_strip_workdir_handles_files_and_the_bare_directory(tmp_path: Path) -> None:
    text = f"{tmp_path}/target.c in {tmp_path}: done"
    assert strip_workdir(text, tmp_path) == "target.c in .: done"
