"""Trace WebSocket protocol, driven by a fake engine (no gcc/gdb needed)."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession
from starlette.websockets import WebSocketDisconnect

from tracelab.api.guards import origin_allowed
from tracelab.api.ws_trace import EMPTY_SOURCE_DETAIL, WS_TRY_AGAIN_LATER

from .conftest import EngineProbe, registry_of, shut_down_after_claim, wait_until

ClientFactory = Callable[..., TestClient]
START = {"action": "start", "code": "int main(void) {\n    return 0; }\n"}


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
    assert messages[0]["schema_version"] == 6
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


def test_a_trace_caught_by_the_shutdown_is_told_to_try_again(
    make_client: ClientFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = make_client()
    shut_down_after_claim(registry_of(client.app), monkeypatch)  # type: ignore[arg-type]
    with client.websocket_connect("/ws/trace") as ws:
        ws.send_json(START)
        messages, code = receive_all(ws)
    assert code == WS_TRY_AGAIN_LATER
    assert [(m["event"], m["error_type"]) for m in messages] == [("error", "ServerBusy")]


def test_a_trace_shut_down_before_its_first_event_is_told_to_try_again(
    make_client: ClientFactory, probe: EngineProbe
) -> None:
    client = make_client(steps=0, block=True)
    with client.websocket_connect("/ws/trace") as ws:
        ws.send_json(START)
        assert probe.started.wait(5)
        registry_of(client.app).shutdown()  # type: ignore[arg-type]
        messages, code = receive_all(ws)
    assert probe.cancelled.is_set()
    assert code == WS_TRY_AGAIN_LATER
    assert [(m["event"], m["error_type"]) for m in messages] == [("error", "ServerBusy")]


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


@pytest.mark.parametrize(
    "origin",
    [
        "https://evil.example",
        "null",  # a sandboxed frame or a file: page
        "http://[::1",  # the rest cannot be parsed as a URL at all
        "http://]",
        "http://[zz]",
    ],
)
def test_foreign_or_malformed_origin_is_refused(
    make_client: ClientFactory, probe: EngineProbe, origin: str
) -> None:
    client = make_client()
    with (
        pytest.raises(WebSocketDisconnect) as exc,
        client.websocket_connect("/ws/trace", headers={"origin": origin}),
    ):
        pass
    assert exc.value.code == 1008
    assert probe.calls == []


def test_an_origin_invalid_under_nfkc_is_refused() -> None:
    assert not origin_allowed("http://a\u2100b", "testserver", ())


# ---------------------------------------------------------------------- recording windows
@pytest.mark.parametrize("bound", ["start", "stop"])
def test_a_window_past_the_source_is_rejected_before_a_slot_is_claimed(
    make_client: ClientFactory, probe: EngineProbe, bound: str
) -> None:
    client = make_client()
    with client.websocket_connect("/ws/trace") as ws:
        ws.send_json({**START, "window": {bound: {"line": 3}}})  # START has 2 lines
        messages, code = receive_all(ws)
    assert code == 1008
    assert [m["error_type"] for m in messages] == ["InvalidWindow"]
    assert "line 3, past the end of the program (2 lines)" in messages[0]["detail"]
    assert probe.calls == []
    assert probe.cancel_events == []  # no engine was ever made: no slot was claimed
    assert registry_of(client.app).active == 0  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("code", "lines"),
    [("int main(void) {\n    return 0;\n}\n", 3), ("int main(void) {\r\n    return 0;\r\n}", 3)],
)
def test_the_window_check_counts_lines_as_the_tracer_does(
    make_client: ClientFactory, probe: EngineProbe, code: str, lines: int
) -> None:
    client = make_client()
    with client.websocket_connect("/ws/trace") as ws:
        ws.send_json({**START, "code": code, "window": {"start": {"line": lines + 1}}})
        messages, close = receive_all(ws)
    assert close == 1008
    assert f"past the end of the program ({lines} lines)" in messages[0]["detail"]
    assert probe.calls == []


def test_a_valid_window_reaches_the_engine(make_client: ClientFactory, probe: EngineProbe) -> None:
    client = make_client(steps=1)
    window = {"start": {"line": 1, "hit": 3}, "stop": {"line": 2}}
    with client.websocket_connect("/ws/trace") as ws:
        ws.send_json({**START, "window": window})
        messages, _ = receive_all(ws)
    assert messages[-1]["event"] == "completed"
    (seen,) = probe.windows
    assert seen is not None
    assert seen.model_dump() == {"start": {"line": 1, "hit": 3}, "stop": {"line": 2, "hit": 1}}


def test_a_disconnect_during_a_fast_forward_cancels_and_frees_the_slot(
    make_client: ClientFactory, probe: EngineProbe
) -> None:
    client = make_client(steps=0, block=True)  # blocks before any snapshot, like a fast-forward
    with client.websocket_connect("/ws/trace") as ws:
        ws.send_json({**START, "window": {"start": {"line": 1}}})
        assert probe.started.wait(5)
    assert probe.cancelled.wait(5)
    assert wait_until(lambda: registry_of(client.app).active == 0)  # type: ignore[arg-type]


def _start_of_size(size: int, filler: str = " ") -> str:
    """A valid start request of exactly ``size`` UTF-8 bytes."""
    empty = json.dumps({**START, "stdin": ""}, ensure_ascii=False)
    room = size - len(empty.encode())
    width = len(filler.encode())
    stdin = filler * (room // width) + " " * (room % width)
    return json.dumps({**START, "stdin": stdin}, ensure_ascii=False)


@pytest.mark.parametrize("binary", [False, True])
@pytest.mark.parametrize("filler", [" ", "€"])
def test_an_oversized_start_request_is_refused(
    make_client: ClientFactory, probe: EngineProbe, filler: str, binary: bool
) -> None:
    client = make_client(max_request_bytes=1024)
    payload = _start_of_size(1025, filler)
    with client.websocket_connect("/ws/trace") as ws:
        if binary:
            ws.send_bytes(payload.encode())
        else:
            ws.send_text(payload)
        messages, code = receive_all(ws)
    assert code == 1009
    assert [m["error_type"] for m in messages] == ["InvalidRequest"]
    assert "1024 bytes" in messages[0]["detail"]
    assert probe.calls == []


def test_a_start_request_of_exactly_the_limit_runs(make_client: ClientFactory) -> None:
    client = make_client(max_request_bytes=1024)
    with client.websocket_connect("/ws/trace") as ws:
        ws.send_text(_start_of_size(1024, "€"))
        messages, code = receive_all(ws)
    assert code == 1000
    assert messages[-1]["event"] == "completed"
