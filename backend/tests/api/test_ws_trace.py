"""Trace WebSocket protocol, driven by a fake engine (no gcc/gdb needed)."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession
from starlette.websockets import WebSocketDisconnect

from tracelab.api.ws_trace import EMPTY_SOURCE_DETAIL, WS_TRY_AGAIN_LATER

from .conftest import EngineProbe, registry_of, wait_until

ClientFactory = Callable[..., TestClient]
START = {"action": "start", "code": "int main(void) { return 0; }\n"}


def receive_all(ws: WebSocketTestSession) -> tuple[list[dict[str, Any]], int]:
    """Every message until the server closes, plus the close code."""
    messages: list[dict[str, Any]] = []
    while True:
        try:
            messages.append(ws.receive_json())
        except WebSocketDisconnect as exc:
            return messages, exc.code


def test_streams_snapshots_then_one_terminal_event(
    make_client: ClientFactory, probe: EngineProbe
) -> None:
    client = make_client(steps=4)
    with client.websocket_connect("/ws/trace") as ws:
        ws.send_json({**START, "stdin": "1 2\n", "trace_mode": "over"})
        messages, code = receive_all(ws)
    assert code == 1000
    assert [m["event"] for m in messages] == ["snapshot"] * 4 + ["completed"]
    assert [m["step"] for m in messages[:4]] == [1, 2, 3, 4]
    assert messages[0]["schema_version"] == 5
    assert messages[-1]["total_steps"] == 4
    assert probe.calls == [(START["code"], "1 2\n", "over")]
    assert probe.closed.is_set()
    assert wait_until(lambda: registry_of(client.app).active == 0)  # type: ignore[arg-type]


def test_trace_mode_defaults_to_into(make_client: ClientFactory, probe: EngineProbe) -> None:
    client = make_client(steps=1)
    with client.websocket_connect("/ws/trace") as ws:
        ws.send_json(START)
        receive_all(ws)
    assert probe.calls[0][2] == "into"


@pytest.mark.parametrize(
    ("payload", "error_type", "fragment"),
    [
        ("not json", "InvalidRequest", "json"),
        (json.dumps({"action": "start"}), "InvalidRequest", "code"),
        (json.dumps({**START, "trace_mode": "sideways"}), "InvalidRequest", "trace_mode"),
        (json.dumps({**START, "surprise": 1}), "InvalidRequest", "surprise"),
        (json.dumps({**START, "code": "x" * 70_000}), "InvalidRequest", "code"),
        (json.dumps({**START, "code": "  \n"}), "EmptySourceError", EMPTY_SOURCE_DETAIL),
    ],
)
def test_bad_start_requests_are_rejected(
    make_client: ClientFactory, probe: EngineProbe, payload: str, error_type: str, fragment: str
) -> None:
    client = make_client()
    with client.websocket_connect("/ws/trace") as ws:
        ws.send_text(payload)
        messages, code = receive_all(ws)
    assert code == 1008
    assert len(messages) == 1
    assert messages[0]["event"] == "error"
    assert messages[0]["error_type"] == error_type
    assert fragment.lower() in messages[0]["detail"].lower()
    assert probe.calls == []


def test_binary_start_frame_is_accepted(make_client: ClientFactory) -> None:
    client = make_client(steps=1)
    with client.websocket_connect("/ws/trace") as ws:
        ws.send_bytes(json.dumps(START).encode())
        messages, _ = receive_all(ws)
    assert messages[-1]["event"] == "completed"


def test_idle_socket_times_out(make_client: ClientFactory) -> None:
    client = make_client(ws_start_timeout_sec=0.2)
    with client.websocket_connect("/ws/trace") as ws:
        messages, code = receive_all(ws)
    assert code == 1008
    assert messages[0]["error_type"] == "StartTimeout"


def test_disconnect_mid_trace_cancels_only_that_session(
    make_client: ClientFactory, probe: EngineProbe
) -> None:
    client = make_client(steps=1, block=True)
    with client.websocket_connect("/ws/trace") as ws:
        ws.send_json(START)
        assert ws.receive_json()["event"] == "snapshot"
        assert registry_of(client.app).active == 1  # type: ignore[arg-type]
    # The engine is closed either while blocked (it then sees the cancel) or still
    # suspended at its last yield (the client's teardown can cancel the server task
    # before it asks for the next event); either way the session is cancelled.
    assert probe.closed.wait(5)
    (cancel_event,) = probe.cancel_events
    assert cancel_event.is_set()
    assert wait_until(lambda: registry_of(client.app).active == 0)  # type: ignore[arg-type]


def test_full_server_answers_busy_and_frees_the_slot_later(
    make_client: ClientFactory, probe: EngineProbe
) -> None:
    client = make_client(steps=1, block=True, max_concurrent_sessions=1)
    with client.websocket_connect("/ws/trace") as first:
        first.send_json(START)
        assert first.receive_json()["event"] == "snapshot"
        with client.websocket_connect("/ws/trace") as second:
            second.send_json(START)
            messages, code = receive_all(second)
        assert code == WS_TRY_AGAIN_LATER
        assert messages == [
            {"event": "error", "error_type": "ServerBusy", "detail": messages[0]["detail"]}
        ]
        assert not probe.cancelled.is_set()  # the running session was left alone
    assert probe.closed.wait(5)
    assert wait_until(lambda: registry_of(client.app).active == 0)  # type: ignore[arg-type]


def test_concurrent_sessions_run_independently(
    make_client: ClientFactory, probe: EngineProbe
) -> None:
    client = make_client(steps=5, max_concurrent_sessions=2)
    with (
        client.websocket_connect("/ws/trace") as a,
        client.websocket_connect("/ws/trace") as b,
    ):
        a.send_json(START)
        b.send_json(START)
        first_a = a.receive_json()
        first_b = b.receive_json()
        rest_a, code_a = receive_all(a)
        rest_b, code_b = receive_all(b)
    assert first_a["step"] == first_b["step"] == 1
    assert rest_a[-1]["event"] == rest_b[-1]["event"] == "completed"
    assert code_a == code_b == 1000
    assert len(probe.calls) == 2


@pytest.mark.parametrize(
    ("origin", "allowed"),
    [
        ("http://testserver", ()),
        ("http://localhost:5173", ("http://localhost:5173",)),
    ],
)
def test_same_or_allowed_origin_passes(
    make_client: ClientFactory, origin: str, allowed: tuple[str, ...]
) -> None:
    client = make_client(steps=1, allowed_origins=allowed)
    with client.websocket_connect("/ws/trace", headers={"origin": origin}) as ws:
        ws.send_json(START)
        messages, _ = receive_all(ws)
    assert messages[-1]["event"] == "completed"


def test_foreign_origin_is_refused(make_client: ClientFactory, probe: EngineProbe) -> None:
    client = make_client()
    with (
        pytest.raises(WebSocketDisconnect) as exc,
        client.websocket_connect("/ws/trace", headers={"origin": "https://evil.example"}),
    ):
        pass
    assert exc.value.code == 1008
    assert probe.calls == []
