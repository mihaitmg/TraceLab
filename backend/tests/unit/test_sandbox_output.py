"""Capped reads and path hygiene shared by gcc and Valgrind output."""

from __future__ import annotations

from pathlib import Path

import pytest

from tracelab.sandbox.output import TRUNCATION_MARKER, HeadTail, read_capped, strip_workdir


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


def _head_tail(limit: int, *chunks: bytes) -> str:
    kept = HeadTail(limit)
    for chunk in chunks:
        kept.feed(chunk)
    return kept.text()


@pytest.mark.parametrize("size", [1, 3, 100])
def test_head_tail_keeps_short_output_whole(size: int) -> None:
    data = "one\ntwo €\nend".encode()
    chunks = [data[i : i + size] for i in range(0, len(data), size)]
    assert _head_tail(len(data), *chunks) == "one\ntwo €\nend"


@pytest.mark.parametrize("size", [1, 7, 10_000])
def test_head_tail_drops_whole_lines_from_the_middle(size: int) -> None:
    data = "".join(f"line {i}\n" for i in range(1000)).encode()
    chunks = [data[i : i + size] for i in range(0, len(data), size)]
    text = _head_tail(40, *chunks)
    assert text == f"line 0\nline 1{TRUNCATION_MARKER}\nline 998\nline 999\n"


def test_head_tail_holds_no_more_than_a_small_multiple_of_its_limit() -> None:
    kept = HeadTail(1000)
    for _ in range(1000):
        kept.feed(b"x" * 999)
        assert kept.held <= 3000


def test_head_tail_replaces_undecodable_bytes() -> None:
    assert _head_tail(100, b"bad \xff byte") == "bad \ufffd byte"
