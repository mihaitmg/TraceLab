"""Process supervision behind ``make dev`` (``scripts/dev.py``)."""

from __future__ import annotations

import importlib.util
import os
import signal
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "dev.py"

pytestmark = pytest.mark.skipif(not Path("/proc").is_dir(), reason="process checks read /proc")


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("dev_supervisor", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses resolve annotations through sys.modules
    spec.loader.exec_module(module)
    return module


dev = _load_script()


def _group_members(pgid: int) -> list[int]:
    """Live (non-zombie) processes of process group ``pgid``."""
    members = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            fields = (entry / "stat").read_text().rsplit(")", 1)[1].split()
        except OSError:
            continue
        if int(fields[2]) == pgid and fields[0] != "Z":
            members.append(int(entry.name))
    return members


def _wait_for_members(pgid: int, count: int) -> None:
    deadline = time.monotonic() + 5
    while len(_group_members(pgid)) < count and time.monotonic() < deadline:
        time.sleep(0.02)
    assert len(_group_members(pgid)) == count


class Launcher:
    """Starts shell snippets as supervised servers and stops leftovers after the test."""

    def __init__(self, cwd: Path) -> None:
        self.cwd = cwd
        self.started: list[Any] = []

    def start(self, name: str, script: str) -> Any:
        server = dev.start_server(name, ["bash", "-c", script], self.cwd, dict(os.environ))
        self.started.append(server)
        return server


@pytest.fixture
def launcher(tmp_path: Path) -> Iterator[Launcher]:
    launcher = Launcher(tmp_path)
    yield launcher
    dev.stop_all(launcher.started, grace_sec=0.5)


def test_each_server_runs_in_its_own_process_group(launcher: Launcher) -> None:
    server = launcher.start("worker", "sleep 30 & wait")
    assert os.getpgid(server.process.pid) == server.process.pid
    assert os.getpgid(server.process.pid) != os.getpgrp()


def test_stop_all_kills_grandchildren_of_every_server(launcher: Launcher) -> None:
    backend = launcher.start("backend", "sleep 30 & sleep 30 & wait")
    frontend = launcher.start("frontend", "sleep 30 & wait")
    _wait_for_members(backend.process.pid, 3)
    _wait_for_members(frontend.process.pid, 2)

    dev.stop_all([backend, frontend], grace_sec=2.0)

    assert _group_members(backend.process.pid) == []
    assert _group_members(frontend.process.pid) == []
    assert backend.process.returncode is not None
    assert frontend.process.returncode is not None


def test_stop_all_escalates_when_a_group_ignores_the_interrupt(launcher: Launcher) -> None:
    stubborn = launcher.start("stubborn", "trap '' INT; sleep 30 & wait")
    _wait_for_members(stubborn.process.pid, 2)
    started = time.monotonic()

    dev.stop_all([stubborn], grace_sec=0.3)

    assert time.monotonic() - started < 3
    assert _group_members(stubborn.process.pid) == []
    assert stubborn.process.returncode == -signal.SIGTERM


def test_watch_reports_the_first_server_that_exits(launcher: Launcher) -> None:
    steady = launcher.start("steady", "sleep 30")
    crashing = launcher.start("crashing", "exit 3")

    exited = dev.watch([steady, crashing], stop_requested=lambda: False)

    assert exited is crashing
    assert crashing.process.returncode == 3
    assert steady.process.poll() is None


def test_watch_returns_nothing_once_a_stop_is_requested(launcher: Launcher) -> None:
    steady = launcher.start("steady", "sleep 30")
    assert dev.watch([steady], stop_requested=lambda: True) is None


def test_the_backend_socket_limit_follows_the_request_limit() -> None:
    commands = dev._commands("127.0.0.1", 8080, max_message_bytes=4321)
    backend = next(argv for name, argv, _ in commands if name == "backend")
    assert backend[backend.index("--ws-max-size") + 1] == "4321"


@pytest.mark.parametrize(
    ("host", "url"),
    [
        ("127.0.0.1", "http://127.0.0.1:8080"),
        ("localhost", "http://localhost:8080"),
        ("::1", "http://[::1]:8080"),
        ("[::1]", "http://[::1]:8080"),
    ],
)
def test_the_vite_proxy_url_brackets_ipv6_hosts(host: str, url: str) -> None:
    assert dev.backend_url(host, 8080) == url


@pytest.mark.parametrize("host", ["::1", "[::1]"])
def test_uvicorn_binds_an_ipv6_host_without_brackets(host: str) -> None:
    """``--host [::1]`` is how a URL spells the address; uvicorn needs the bare literal."""
    [(_, backend, _), _] = dev._commands(host, 8080, max_message_bytes=4321)
    assert backend[backend.index("--host") + 1] == "::1"
    assert dev.backend_url(host, 8080) == "http://[::1]:8080"
