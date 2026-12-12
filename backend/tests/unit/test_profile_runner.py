"""Callgrind command line (no valgrind needed)."""

from __future__ import annotations

from pathlib import Path

from tracelab.config import Settings
from tracelab.valgrind.profile_runner import (
    CACHE_FLAGS,
    CALLGRIND_FLAGS,
    callgrind_argv,
    read_profile_text,
)


def _argv(simulate_cache: bool) -> list[str]:
    return callgrind_argv(
        Path("/w/target"),
        Path("/w/callgrind.out"),
        Path("/w/callgrind.log"),
        Settings(),
        simulate_cache=simulate_cache,
    )


def test_argv_is_prlimit_wrapped_and_geometry_fixed() -> None:
    for simulate in (False, True):
        argv = _argv(simulate)
        assert argv[0] == "prlimit"
        assert f"--as={Settings().valgrind_address_space_bytes}" in argv
        start = argv.index("valgrind")
        assert argv[start + 1 : start + 1 + len(CALLGRIND_FLAGS)] == list(CALLGRIND_FLAGS)
        assert all((flag in argv) is simulate for flag in CACHE_FLAGS)
        assert argv[-3:] == [
            "--callgrind-out-file=/w/callgrind.out",
            "--log-file=/w/callgrind.log",
            "/w/target",
        ]
    assert "--I1=32768,8,64" in CACHE_FLAGS
    assert "--LL=8388608,16,64" in CACHE_FLAGS


def test_collection_is_scoped_to_main_with_separated_recursion() -> None:
    assert "--toggle-collect=main" in CALLGRIND_FLAGS
    assert "--separate-recs=2" in CALLGRIND_FLAGS


def test_capped_profile_read_drops_the_cut_line(tmp_path: Path) -> None:
    path = tmp_path / "callgrind.out"
    path.write_text("events: Ir\n16 123456\n17 9\n")
    assert read_profile_text(path, 1 << 10) == "events: Ir\n16 123456\n17 9\n"
    assert read_profile_text(path, 16) == "events: Ir\n"
    assert read_profile_text(tmp_path / "missing", 16) == ""
