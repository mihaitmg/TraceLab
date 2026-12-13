"""Audit, health, size limit, CORS and static frontend routes (fake auditor)."""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tracelab import __version__
from tracelab.api.app import create_app
from tracelab.config import Settings
from tracelab.contracts.audit import AuditResponse
from tracelab.contracts.protocol import MAX_SOURCE_BYTES

from .conftest import EngineProbe, fake_engine_factory, registry_of

ClientFactory = Callable[..., TestClient]


def test_health_reports_capacity(make_client: ClientFactory) -> None:
    client = make_client(max_concurrent_sessions=3)
    body = client.get("/api/health").json()
    assert body == {
        "status": "ok",
        "service": "tracelab",
        "version": __version__,
        "schema_version": 6,
        "active_sessions": 0,
        "capacity": 3,
    }


@pytest.mark.parametrize("path", ["/api/audit", "/api/analyze/memory"])
def test_audit_routes(make_client: ClientFactory, path: str) -> None:
    client = make_client()
    response = client.post(path, json={"code": "int main(){}", "stdin": "7"})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert body["is_clean"] is True
    assert body["stdout"] == "12:7"
    assert set(body) >= {"heap_summary", "leak_summary", "errors", "log", "detail", "signal"}


@pytest.mark.parametrize(
    "payload",
    [{}, {"code": 5}, {"code": "x", "extra": 1}, {"code": "x" * (MAX_SOURCE_BYTES + 1)}],
)
def test_audit_validation_errors(make_client: ClientFactory, payload: object) -> None:
    client = make_client(max_request_bytes=1 << 20)
    assert client.post("/api/audit", json=payload).status_code == 422


def test_oversized_body_is_rejected_before_parsing(make_client: ClientFactory) -> None:
    client = make_client(max_request_bytes=1024)
    response = client.post("/api/audit", json={"code": "x" * 2000})
    assert response.status_code == 413


def test_chunked_body_without_length_is_refused(make_client: ClientFactory) -> None:
    client = make_client()

    def chunks() -> object:
        yield b'{"code": "int main(){}"}'

    response = client.post(
        "/api/audit", content=chunks(), headers={"content-type": "application/json"}
    )
    assert response.status_code == 411


def test_audit_when_full_returns_503(api_settings: Settings) -> None:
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
        settings, engine_factory=fake_engine_factory(EngineProbe()), auditor=slow_auditor
    )
    with TestClient(app) as client:
        results: list[int] = []
        worker = threading.Thread(
            target=lambda: results.append(client.post("/api/audit", json={"code": "x"}).status_code)
        )
        worker.start()
        assert entered.wait(5)
        busy = client.post("/api/audit", json={"code": "x"})
        gate.set()
        worker.join(5)
    assert busy.status_code == 503
    assert busy.headers["retry-after"] == "2"
    assert results == [200]


def test_cancelling_the_registry_stops_a_running_audit(api_settings: Settings) -> None:
    entered = threading.Event()
    stopped: list[bool] = []

    def auditor(
        code: str, stdin: str | None, settings: Settings, *, cancel_event: threading.Event
    ) -> AuditResponse:
        entered.set()
        stopped.append(cancel_event.wait(5))
        return AuditResponse(status="error", detail="cancelled")

    app = create_app(
        api_settings, engine_factory=fake_engine_factory(EngineProbe()), auditor=auditor
    )
    with TestClient(app) as client:
        worker = threading.Thread(target=lambda: client.post("/api/audit", json={"code": "x"}))
        worker.start()
        assert entered.wait(5)
        registry_of(app).cancel_all()
        worker.join(5)
    assert stopped == [True]
    assert registry_of(app).active == 0
    assert registry_of(app).active == 0


def test_cors_is_off_by_default(make_client: ClientFactory) -> None:
    client = make_client()
    response = client.get("/api/health", headers={"origin": "http://localhost:5173"})
    assert "access-control-allow-origin" not in response.headers


def test_cors_for_configured_origin_without_credentials(make_client: ClientFactory) -> None:
    client = make_client(allowed_origins=("http://localhost:5173",))
    response = client.options(
        "/api/audit",
        headers={
            "origin": "http://localhost:5173",
            "access-control-request-method": "POST",
            "access-control-request-headers": "content-type",
        },
    )
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "access-control-allow-credentials" not in response.headers


def test_static_frontend_is_served_at_root(make_client: ClientFactory, tmp_path: Path) -> None:
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<!doctype html><title>TraceLab</title>")
    client = make_client(static_dir=dist)
    assert "TraceLab" in client.get("/").text
    assert client.get("/api/health").json()["status"] == "ok"


def test_openapi_lives_under_api(make_client: ClientFactory) -> None:
    client = make_client()
    paths = client.get("/api/openapi.json").json()["paths"]
    assert "/api/audit" in paths
    assert "/api/analyze/memory" not in paths  # alias hidden from the schema
