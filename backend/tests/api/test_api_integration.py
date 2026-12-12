"""The real app end to end: WebSocket traces through gcc + gdb, audits through valgrind."""

from __future__ import annotations

import os
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession
from starlette.websockets import WebSocketDisconnect

from tracelab.api.app import create_app
from tracelab.config import Settings
from tracelab.sandbox.alloc_shim import SHIM_CACHE_DIR

from .conftest import registry_of, wait_until

FIXTURES = Path(__file__).parents[1] / "fixtures" / "c"

if not all(shutil.which(tool) for tool in ("gcc", "gdb", "valgrind")):
    pytest.skip("gcc, gdb and valgrind are required", allow_module_level=True)

pytestmark = pytest.mark.integration


def _children() -> list[int]:
    me = os.getpid()
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            fields = (entry / "stat").read_text().rsplit(")", 1)[1].split()
        except OSError:
            continue
        if int(fields[1]) == me and fields[0] != "Z":
            found.append(int(entry.name))
    return found


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        workspace_root=tmp_path / "workspace",
        session_timeout_sec=30.0,
        max_concurrent_sessions=3,
    )
    with TestClient(create_app(settings)) as test_client:
        yield test_client
    assert wait_until(lambda: not _children()), f"leftover processes: {_children()}"
    leftovers = [p.name for p in (tmp_path / "workspace").iterdir()]
    assert leftovers in ([], [SHIM_CACHE_DIR])  # the dev shim cache outlives sessions


def start(ws: WebSocketTestSession, fixture: str, **extra: object) -> None:
    ws.send_json({"action": "start", "code": (FIXTURES / fixture).read_text(), **extra})


def drain(ws: WebSocketTestSession) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    code = None
    while code is None:
        try:
            messages.append(ws.receive_json())
        except WebSocketDisconnect as exc:
            code = exc.code
    assert code == 1000
    return messages


def test_websocket_trace_of_a_real_program(client: TestClient) -> None:
    with client.websocket_connect("/ws/trace") as ws:
        start(ws, "doubly_list.c")
        messages = drain(ws)
    snapshots = [m for m in messages if m["event"] == "snapshot"]
    assert snapshots
    assert messages[-1]["event"] == "completed"
    assert messages[-1]["total_steps"] == len(snapshots)
    assert all(m["source_file"] == "target.c" for m in snapshots)
    assert any(m["graph"]["nodes"] for m in snapshots)


def test_stdin_and_trace_mode_reach_the_engine(client: TestClient) -> None:
    def lines(mode: str) -> list[int]:
        with client.websocket_connect("/ws/trace") as ws:
            start(ws, "calls.c", trace_mode=mode)
            return [m["line"] for m in drain(ws) if m["event"] == "snapshot"]

    assert len(lines("over")) < len(lines("into"))

    with client.websocket_connect("/ws/trace") as ws:
        start(ws, "stdin_scanf.c", stdin="4 5 6\n")
        messages = drain(ws)
    output = "".join(m.get("stdout_delta") or "" for m in messages)
    assert "count=3 total=15" in output


def test_compile_errors_are_reported(client: TestClient) -> None:
    with client.websocket_connect("/ws/trace") as ws:
        ws.send_json({"action": "start", "code": "int main(void) { return nope; }"})
        messages = drain(ws)
    assert [m["event"] for m in messages] == ["compile_error"]
    assert "nope" in messages[0]["stderr"]


def test_concurrent_traces_do_not_kill_each_other(client: TestClient) -> None:
    """Legacy defect: starting a trace terminated every other user's tracer."""
    with (
        client.websocket_connect("/ws/trace") as a,
        client.websocket_connect("/ws/trace") as b,
    ):
        start(a, "avl_rotations.c")
        assert a.receive_json()["event"] == "snapshot"  # a is mid-trace
        start(b, "circular_list.c")
        messages_b = drain(b)
        messages_a = drain(a)
    assert messages_a[-1]["event"] == "completed"
    assert messages_b[-1]["event"] == "completed"


def test_disconnect_mid_trace_kills_gdb(client: TestClient) -> None:
    with client.websocket_connect("/ws/trace") as ws:
        start(ws, "avl_rotations.c")
        for _ in range(5):
            assert ws.receive_json()["event"] == "snapshot"
        assert _children()  # gdb is running
    app = client.app
    assert wait_until(lambda: registry_of(app).active == 0)  # type: ignore[arg-type]
    assert wait_until(lambda: not _children())


def test_audit_endpoint_runs_memcheck(client: TestClient) -> None:
    response = client.post("/api/audit", json={"code": (FIXTURES / "leak_and_uaf.c").read_text()})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert body["is_clean"] is False
    kinds = {e["kind"] for e in body["errors"]}
    assert {"InvalidRead", "Leak_DefinitelyLost"} <= kinds
    assert body["leak_summary"]["definitely_lost_bytes"] == 16
    assert body["heap_summary"]["total_allocs"] >= 2


def test_profile_endpoint_runs_callgrind(client: TestClient) -> None:
    code = (FIXTURES / "profile_cache_traversal.c").read_text()
    response = client.post("/api/profile", json={"code": code, "simulate_cache": True})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert body["complete"] is True
    assert body["cache"]["simulated"] is True
    assert [lv["name"] for lv in body["cache"]["levels"]] == ["I1", "D1", "LL"]
    functions = {f["name"]: f for f in body["functions"]}
    rows, cols = functions["by_rows"]["self_cost"], functions["by_cols"]["self_cost"]
    assert cols["d1mr"] > 10 * rows["d1mr"]
    assert all(line["file"] == "target.c" for line in body["lines"])
