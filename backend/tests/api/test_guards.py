"""The HTTP body limit at the ASGI level, where a client controls the exact framing."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from tracelab.api.app import create_app
from tracelab.config import Settings

from .conftest import EngineProbe, fake_auditor, fake_engine_factory

LIMIT = 1024
Headers = list[tuple[bytes, bytes]]


def post_audit(settings: Settings, headers: Headers, chunks: list[bytes]) -> tuple[int, int]:
    """``(status, chunks read)`` of an audit request framed by ``headers``."""
    app = create_app(
        settings.model_copy(update={"max_request_bytes": LIMIT}),
        engine_factory=fake_engine_factory(EngineProbe()),
        auditor=fake_auditor,
    )
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/audit",
        "raw_path": b"/api/audit",
        "query_string": b"",
        "root_path": "",
        "headers": [(b"host", b"test"), (b"content-type", b"application/json"), *headers],
        "client": ("test", 1),
        "server": ("test", 80),
    }
    read = 0
    sent: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        nonlocal read
        if read >= len(chunks):
            return {"type": "http.disconnect"}
        read += 1
        more = read < len(chunks)
        return {"type": "http.request", "body": chunks[read - 1], "more_body": more}

    async def send(message: Any) -> None:
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    return sent[0]["status"], read


BODY = json.dumps({"code": "int main(){}"}).encode()


@pytest.mark.parametrize(
    "headers",
    [
        [(b"transfer-encoding", b"chunked")],
        [(b"transfer-encoding", b"Chunked")],
        [(b"transfer-encoding", b"CHUNKED")],
        [(b"transfer-encoding", b"gzip, Chunked")],
        [(b"transfer-encoding", b"chunked"), (b"content-length", b"5")],
        [(b"content-length", b"5"), (b"transfer-encoding", b"Chunked")],
    ],
)
def test_any_transfer_encoding_is_refused_unread(api_settings: Settings, headers: Headers) -> None:
    assert post_audit(api_settings, headers, [BODY]) == (411, 0)


def test_a_body_streamed_without_a_length_is_cut_at_the_limit(api_settings: Settings) -> None:
    status, read = post_audit(api_settings, [], [b"x" * 500] * 100)
    assert status == 413
    assert read == 3  # the chunk that crossed the limit is the last one read


def test_a_body_longer_than_declared_is_cut_at_the_limit(api_settings: Settings) -> None:
    status, read = post_audit(api_settings, [(b"content-length", b"5")], [b"x" * 500] * 100)
    assert (status, read) == (413, 3)


def test_a_small_body_without_a_length_is_served(api_settings: Settings) -> None:
    assert post_audit(api_settings, [], [BODY[:10], BODY[10:]]) == (200, 2)


def test_a_body_of_exactly_the_limit_is_served(api_settings: Settings) -> None:
    body = BODY + b" " * (LIMIT - len(BODY))
    length = (b"content-length", str(LIMIT).encode())
    assert post_audit(api_settings, [length], [body])[0] == 200


@pytest.mark.parametrize("length", [b"abc", b"-1", b"", b"5x", b"0x10"])
def test_a_non_numeric_length_is_refused_unread(api_settings: Settings, length: bytes) -> None:
    """A malformed request, not a large one: uvicorn answers it itself, other servers may not."""
    assert post_audit(api_settings, [(b"content-length", length)], [BODY]) == (400, 0)


def test_a_length_of_thousands_of_digits_is_too_large_unread(api_settings: Settings) -> None:
    """Python's ``int()`` refuses strings over 4,300 digits: the length is compared first."""
    assert post_audit(api_settings, [(b"content-length", b"9" * 5000)], [BODY]) == (413, 0)


def test_leading_zeros_do_not_make_a_length_too_large(api_settings: Settings) -> None:
    length = (b"content-length", b"0" * 5000 + str(len(BODY)).encode())
    assert post_audit(api_settings, [length], [BODY])[0] == 200
