"""Request guards: browser origin policy and request body size limit."""

from __future__ import annotations

from collections.abc import Sequence
from urllib.parse import urlsplit

from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send


def origin_allowed(origin: str | None, host: str | None, allowed: Sequence[str]) -> bool:
    """Same-origin and explicitly allowed origins pass; non-browser clients send none.
    An origin that is not a valid URL is refused like a foreign one.

    Browsers do not apply CORS to WebSockets, so the trace socket checks this
    itself to stop arbitrary pages from driving the debugger (CSWSH).
    """
    if origin is None:
        return True
    if origin in allowed:
        return True
    try:
        netloc = urlsplit(origin).netloc.lower()
    except ValueError:  # no browser sends it (``http://[::1``): refuse, do not crash
        return False
    return bool(netloc) and host is not None and netloc == host.lower()


class BodySizeLimit:
    """Reject HTTP bodies over ``max_bytes``: unread when the headers already tell, else as
    soon as the bytes received cross the limit (a server may frame a body in other ways
    than a length, HTTP/2 for one)."""

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope["headers"])
        if b"transfer-encoding" in headers:  # it overrides any length sent beside it
            await JSONResponse({"detail": "Content-Length is required"}, 411)(scope, receive, send)
            return
        length = headers.get(b"content-length")
        if length is not None and not length.isdigit():
            await JSONResponse({"detail": "Content-Length is no number"}, 400)(scope, receive, send)
            return
        if length is not None and self._over_limit(length):
            await JSONResponse({"detail": self._too_large}, 413)(scope, receive, send)
            return
        await self.app(scope, self._counted(receive), send)

    def _over_limit(self, length: bytes) -> bool:
        """``length`` (decimal digits) is above the limit; compared by digit count first,
        since ``int()`` refuses strings of more than 4,300 digits."""
        digits = length.lstrip(b"0")
        if len(digits) > len(str(self.max_bytes)):
            return True
        return int(digits or b"0") > self.max_bytes

    @property
    def _too_large(self) -> str:
        return f"Request body exceeds {self.max_bytes} bytes"

    def _counted(self, receive: Receive) -> Receive:
        received = 0

        async def counted() -> Message:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > self.max_bytes:
                raise HTTPException(413, self._too_large)
            return message

        return counted
