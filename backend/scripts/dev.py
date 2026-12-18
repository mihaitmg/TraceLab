"""Run the backend and the frontend dev servers together (``make dev``).

Usage: ``uv run python scripts/dev.py [--host 127.0.0.1] [--port 8080]`` from ``backend/``.

The backend (``uvicorn --reload``) and the Vite dev server each run in their own
session and process group, so the terminal's Ctrl+C reaches only this supervisor.
It then stops every process of both groups (uvicorn's reloader and worker, npm and
the Vite node process): SIGINT first, as the terminal would have sent, then SIGTERM,
then SIGKILL for anything still alive after a grace period. When either server exits
on its own (a port already in use, a crash), the other one is stopped too.

Outside Docker there is no ``/sandbox`` tmpfs, so per-session workspaces default to
``/tmp/tracelab-workspace`` (``TRACELAB_WORKSPACE_ROOT`` overrides it).
"""

from __future__ import annotations

import argparse
import contextlib
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import FrameType

from tracelab.config import get_settings

BACKEND_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BACKEND_DIR.parent / "frontend"
DEFAULT_WORKSPACE_ROOT = "/tmp/tracelab-workspace"  # noqa: S108 - local development only
GRACE_SEC = 5.0
POLL_SEC = 0.1
STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGKILL)
"""Sent to every live server group in turn, each after the previous one's grace period."""


@dataclass(frozen=True, slots=True)
class Server:
    name: str
    process: subprocess.Popen[bytes]


def start_server(name: str, argv: Sequence[str], cwd: Path, env: Mapping[str, str]) -> Server:
    """Start ``argv`` as the leader of a new session (and process group)."""
    process = subprocess.Popen(
        list(argv), cwd=cwd, env=dict(env), stdin=subprocess.DEVNULL, start_new_session=True
    )
    return Server(name, process)


def group_alive(server: Server) -> bool:
    """True while any process of the server's group (not only its leader) is alive."""
    server.process.poll()  # reap an exited leader so it no longer counts as a member
    try:
        os.killpg(server.process.pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:  # pragma: no cover - the group id now belongs to someone else
        return False
    return True


def stop_all(servers: Sequence[Server], grace_sec: float = GRACE_SEC) -> None:
    """Stop every process of every server group, escalating SIGINT -> SIGTERM -> SIGKILL."""
    for sig in STOP_SIGNALS:
        alive = [s for s in servers if group_alive(s)]
        if not alive:
            break
        for server in alive:
            try:
                os.killpg(server.process.pid, sig)
            except ProcessLookupError:
                continue
        deadline = time.monotonic() + (grace_sec if sig is not signal.SIGKILL else 1.0)
        while time.monotonic() < deadline and any(group_alive(s) for s in alive):
            time.sleep(min(POLL_SEC, grace_sec))
    for server in servers:
        with contextlib.suppress(subprocess.TimeoutExpired):  # SIGKILL cannot be ignored
            server.process.wait(timeout=1.0)


def watch(servers: Sequence[Server], stop_requested: Callable[[], bool]) -> Server | None:
    """Wait until a server exits (returned) or a stop is requested (``None``)."""
    while not stop_requested():
        for server in servers:
            if server.process.poll() is not None:
                return server
        time.sleep(POLL_SEC)
    return None


def _commands(host: str, port: int, *, max_message_bytes: int) -> list[tuple[str, list[str], Path]]:
    # ``[::1]`` is how a URL spells an IPv6 host; uvicorn binds the bare literal.
    bind = host[1:-1] if host.startswith("[") and host.endswith("]") else host
    backend = [
        sys.executable,
        "-m",
        "uvicorn",
        "tracelab.api.app:create_app",
        "--factory",
        "--reload",
        "--reload-dir",
        str(BACKEND_DIR / "src"),
        "--host",
        bind,
        "--port",
        str(port),
        "--ws-max-size",
        str(max_message_bytes),
    ]
    return [("backend", backend, BACKEND_DIR), ("frontend", ["npm", "run", "dev"], FRONTEND_DIR)]


def backend_url(host: str, port: int) -> str:
    """The backend's URL for the Vite proxy; an IPv6 literal needs brackets."""
    bracketed = f"[{host}]" if ":" in host and not host.startswith("[") else host
    return f"http://{bracketed}:{port}"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the TraceLab dev servers.")
    parser.add_argument("--host", default="127.0.0.1", help="backend bind address")
    parser.add_argument("--port", type=int, default=8080, help="backend port")
    args = parser.parse_args(argv)

    env = dict(os.environ)
    workspace = Path(env.setdefault("TRACELAB_WORKSPACE_ROOT", DEFAULT_WORKSPACE_ROOT))
    workspace.mkdir(parents=True, exist_ok=True)
    env.setdefault("TRACELAB_BACKEND_URL", backend_url(args.host, args.port))  # Vite proxy

    commands = _commands(args.host, args.port, max_message_bytes=get_settings().max_request_bytes)

    received: list[int] = []

    def request_stop(signum: int, _frame: FrameType | None) -> None:
        received.append(signum)

    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, request_stop)

    print(f"dev: session workspaces in {workspace}", flush=True)
    servers: list[Server] = []
    exited: Server | None = None
    try:
        for name, command, cwd in commands:
            servers.append(start_server(name, command, cwd, env))
        exited = watch(servers, stop_requested=lambda: bool(received))
        if exited is not None:
            others = ", ".join(s.name for s in servers if s is not exited) or "nothing else"
            print(
                f"dev: {exited.name} exited with status {exited.process.returncode}; "
                f"stopping {others}",
                file=sys.stderr,
                flush=True,
            )
    finally:
        stop_all(servers)
    if received:
        return 128 + received[0]
    code = exited.process.returncode if exited is not None else 0
    return code if code and code > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
