"""Request guards: browser origin policy and request body size limit."""

from __future__ import annotations

from collections.abc import Sequence
from urllib.parse import urlsplit

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send


def origin_allowed(origin: str | None, host: str | None, allowed: Sequence[str]) -> bool:
    """Same-origin and explicitly allowed origins pass; non-browser clients send none.

    Browsers do not apply CORS to WebSockets, so the trace socket checks this
    itself to stop arbitrary pages from driving the debugger (CSWSH).
    """
    if origin is None:
        return True
    if origin in allowed:
        return True
    netloc = urlsplit(origin).netloc.lower()
    return bool(netloc) and host is not None and netloc == host.lower()


class BodySizeLimit:
    """Reject HTTP bodies over ``max_bytes`` before any of them is read."""

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            headers = dict(scope["headers"])
            length = headers.get(b"content-length")
            if length is None and b"chunked" in headers.get(b"transfer-encoding", b""):
                await JSONResponse({"detail": "Content-Length is required"}, 411)(
                    scope, receive, send
                )
                return
            if length is not None and (not length.isdigit() or int(length) > self.max_bytes):
                await JSONResponse({"detail": f"Request body exceeds {self.max_bytes} bytes"}, 413)(
                    scope, receive, send
                )
                return
        await self.app(scope, receive, send)
