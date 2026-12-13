"""The on-demand Callgrind profile endpoint (fake profiler)."""

from __future__ import annotations

import threading
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from tracelab.api.app import create_app
from tracelab.config import Settings
from tracelab.contracts.audit import AuditResponse
from tracelab.contracts.profile import ProfileResponse
from tracelab.contracts.protocol import MAX_SOURCE_BYTES

from .conftest import EngineProbe, fake_engine_factory, fake_profiler, registry_of

ClientFactory = Callable[..., TestClient]


@pytest.mark.parametrize(
    ("payload", "stdout"),
    [
        ({"code": "int main(){}"}, "12:None:False:True"),
        ({"code": "int main(){}", "stdin": "7", "simulate_cache": True}, "12:7:True:True"),
        ({"code": "int main(){}", "bind_now": False}, "12:None:False:False"),
    ],
)
def test_profile_route_passes_the_run_options(
    make_client: ClientFactory, payload: object, stdout: str
) -> None:
    response = make_client().post("/api/profile", json=payload)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert body["stdout"] == stdout
    assert body["bind_now"] is stdout.endswith("True")
    assert set(body) >= {"totals", "user_self", "functions", "lines", "cache", "complete"}
    assert body["cache"] is None


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"code": 5},
        {"code": "x", "simulate_cache": "yes"},
        {"code": "x", "simulate_cache": 1},
        {"code": "x", "bind_now": "no"},
        {"code": "x", "bind_now": 0},
        {"code": "x", "extra": 1},
        {"code": "x" * (MAX_SOURCE_BYTES + 1)},
    ],
)
def test_profile_validation_errors(make_client: ClientFactory, payload: object) -> None:
    client = make_client(max_request_bytes=1 << 20)
    assert client.post("/api/profile", json=payload).status_code == 422


def test_profile_when_full_returns_503(api_settings: Settings) -> None:
    """A running audit holds the only slot: a profile is refused, then admitted."""
    gate = threading.Event()
    entered = threading.Event()

    def slow_auditor(
        code: str, stdin: str | None, settings: Settings, *, cancel_event: threading.Event
    ) -> AuditResponse:
        entered.set()
        gate.wait(5)
        return AuditResponse(status="completed")

    settings = api_settings.model_copy(update={"max_concurrent_sessions": 1})
    app = create_app(
        settings,
        engine_factory=fake_engine_factory(EngineProbe()),
        auditor=slow_auditor,
        profiler=fake_profiler,
    )
    with TestClient(app) as client:
        results: list[int] = []
        worker = threading.Thread(
            target=lambda: results.append(client.post("/api/audit", json={"code": "x"}).status_code)
        )
        worker.start()
        assert entered.wait(5)
        busy = client.post("/api/profile", json={"code": "x"})
        gate.set()
        worker.join(5)
        admitted = client.post("/api/profile", json={"code": "x"})
    assert busy.status_code == 503
    assert busy.headers["retry-after"] == "2"
    assert results == [200]
    assert admitted.status_code == 200
    assert registry_of(app).active == 0


def test_profile_holds_a_profile_slot(api_settings: Settings) -> None:
    seen: list[set[str]] = []
    holder: dict[str, object] = {}

    def profiler(
        code: str,
        stdin: str | None,
        simulate_cache: bool,
        settings: Settings,
        bind_now: bool,
        *,
        cancel_event: threading.Event,
    ) -> ProfileResponse:
        app = holder["app"]
        seen.append({h.kind for h in registry_of(app).sessions()})  # type: ignore[arg-type]
        return ProfileResponse(status="completed")

    app = create_app(
        api_settings, engine_factory=fake_engine_factory(EngineProbe()), profiler=profiler
    )
    holder["app"] = app
    with TestClient(app) as client:
        assert client.post("/api/profile", json={"code": "x"}).status_code == 200
    assert seen == [{"profile"}]
    assert registry_of(app).active == 0


def test_profile_is_in_the_openapi_schema(make_client: ClientFactory) -> None:
    paths = make_client().get("/api/openapi.json").json()["paths"]
    assert "post" in paths["/api/profile"]
