"""The container smoke test's own result checks (the Docker gate runs the rest)."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "smoke.py"


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("smoke", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


smoke = _load_script()


def _result(
    returncode: int, stdout: str = "", stderr: str = ""
) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(["docker"], returncode, stdout, stderr)


def test_last_field_reads_the_value_of_a_status_line() -> None:
    assert smoke.last_field(_result(0, "CapEff:\t0000000000000000\n"), "CapEff") == (
        "0000000000000000"
    )


@pytest.mark.parametrize(
    "result",
    [
        pytest.param(_result(0, ""), id="empty-output"),
        pytest.param(_result(1, "", "grep: /proc/self/status: No such file"), id="failed"),
    ],
)
def test_last_field_fails_with_a_message_instead_of_an_index_error(
    result: subprocess.CompletedProcess[str],
) -> None:
    with pytest.raises(smoke.SmokeFailure, match="CapEff"):
        smoke.last_field(result, "CapEff")


def test_read_only_rootfs_passes_on_the_mount_flag() -> None:
    smoke.check_read_only_rootfs(_result(0, "1\n"))


def test_read_only_rootfs_fails_on_a_writable_mount() -> None:
    # The service user cannot write to root-owned /app either way, so only the mount
    # flag tells a read-only root filesystem from a writable one.
    with pytest.raises(smoke.SmokeFailure, match="root filesystem is writable"):
        smoke.check_read_only_rootfs(_result(0, "0\n"))


def test_read_only_rootfs_fails_when_the_probe_fails() -> None:
    with pytest.raises(smoke.SmokeFailure, match="no python"):
        smoke.check_read_only_rootfs(_result(127, "", "no python"))


def test_read_only_probe_reports_the_mount_flag_of_this_host() -> None:
    probe = subprocess.run(
        [sys.executable, "-c", smoke.READ_ONLY_ROOT_PROBE],
        capture_output=True,
        text=True,
        check=True,
    )
    assert probe.stdout.strip() in {"0", "1"}


def test_leftovers_name_the_debugger_processes() -> None:
    assert smoke.leftover_processes(_result(0, "uvicorn\ngdb\nsh\ntarget\n")) == ["gdb", "target"]


def test_a_failed_process_listing_is_reported_as_such() -> None:
    message = smoke.leftovers_failure(_result(1, "", "sh: cannot exec"), [])
    assert "could not list" in message
    assert "sh: cannot exec" in message


def test_leftover_debuggers_are_reported_by_name() -> None:
    assert smoke.leftovers_failure(_result(0, "gdb\n"), ["gdb"]) == "leftover processes: ['gdb']"


def test_leftovers_are_whole_process_names() -> None:
    """``/proc/*/comm`` holds one name per line, and a name may hold a space."""
    ps = _result(0, "uvicorn\nrsync target\ngdb worker\n")
    assert smoke.leftover_processes(ps) == ["gdb worker"]
