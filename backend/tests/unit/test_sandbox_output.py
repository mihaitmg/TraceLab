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


def test_head_tail_cuts_a_line_longer_than_the_limit_between_words() -> None:
    data = " ".join(f"w{i}" for i in range(1000)).encode()
    assert _head_tail(40, data) == f"w0 w1 w2 w3 w4 w5{TRUNCATION_MARKER}\nw996 w997 w998 w999"


@pytest.mark.parametrize("limit", range(600, 900))
def test_head_tail_never_leaves_part_of_a_sandbox_path(tmp_path: Path, limit: int) -> None:
    """Every cut offset within one repeated diagnostic: no path survives in part."""
    workdir = tmp_path / "trace-1"
    data = f"{workdir}/target.c:1:1: error: €€ ".encode() * 300
    head, tail = strip_workdir(_head_tail(limit, data), workdir).split(TRUNCATION_MARKER)
    assert "/" not in head + tail
    assert "\ufffd" not in head + tail
    assert head.startswith("target.c:1:1: error: €€ target.c")
    assert tail.endswith("target.c:1:1: error: €€ ")


def test_head_tail_drops_a_single_word_longer_than_the_limit() -> None:
    assert _head_tail(40, b"x" * 1000) == f"{TRUNCATION_MARKER}\n"


WORDS = " ".join(f"w{i}" for i in range(1000))


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (WORDS + "\n", f"w0 w1 w2 w3 w4 w5{TRUNCATION_MARKER}\nw997 w998 w999\n"),
        ("\n" + WORDS, f"\nw0 w1 w2 w3 w4 w5{TRUNCATION_MARKER}\nw996 w997 w998 w999"),
    ],
)
def test_head_tail_cuts_between_words_beside_a_lone_line_break(data: str, expected: str) -> None:
    """A line break at the very edge of a kept part leaves nothing whole there: the cut
    falls back to whitespace, as on a line with no break at all."""
    assert _head_tail(40, data.encode()) == expected
