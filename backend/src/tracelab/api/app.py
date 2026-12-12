"""FastAPI application factory.

``uvicorn tracelab.api.app:create_app --factory`` builds the app from
``TRACELAB_*`` settings. In the container the built frontend is served from the
same origin, so no CORS is needed unless extra origins are configured.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from tracelab import __version__
from tracelab.api import routes_audit, routes_health, routes_profile, ws_trace
from tracelab.api.guards import BodySizeLimit
from tracelab.api.services import Auditor, Profiler, Services
from tracelab.config import Settings, get_settings
from tracelab.trace.registry import SessionRegistry
from tracelab.trace.runner import EngineFactory, default_engine_factory
from tracelab.valgrind.profile_runner import run_callgrind
from tracelab.valgrind.runner import run_memcheck


def create_app(
    settings: Settings | None = None,
    *,
    engine_factory: EngineFactory = default_engine_factory,
    auditor: Auditor = run_memcheck,
    profiler: Profiler = run_callgrind,
) -> FastAPI:
    settings = settings or get_settings()
    services = Services(
        settings=settings,
        registry=SessionRegistry(settings.max_concurrent_sessions),
        engine_factory=engine_factory,
        auditor=auditor,
        profiler=profiler,
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            # Cancel live sessions and wait until their gdb/valgrind trees are gone.
            await asyncio.to_thread(services.registry.shutdown)

    app = FastAPI(
        title="TraceLab",
        version=__version__,
        description="Deterministic DWARF-driven C execution and memory visualization API",
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.state.services = services
    app.add_middleware(BodySizeLimit, max_bytes=settings.max_request_bytes)
    if settings.allowed_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(settings.allowed_origins),
            allow_methods=["GET", "POST"],
            allow_headers=["Content-Type"],
            allow_credentials=False,
        )

    app.include_router(routes_health.router)
    app.include_router(routes_audit.router)
    app.include_router(routes_profile.router)
    app.include_router(ws_trace.router)
    if settings.static_dir is not None:
        app.mount("/", StaticFiles(directory=settings.static_dir, html=True), name="frontend")
    return app
