# syntax=docker/dockerfile:1.7
#
# TraceLab image, built from the repository root:
#   docker build -f docker/Dockerfile --target runtime -t tracelab:local .
#
# Stages:
#   frontend-build  Vite production bundle (placeholder page until the frontend exists)
#   toolchain       gcc + gdb + valgrind + libc debug symbols + python + tini + prlimit
#   deps            locked runtime virtualenv (uv, no dev tools)
#   test-env        deps + dev tools + tests (debuggable: docker run tracelab:test-env ...)
#   test            runs ruff, mypy --strict and the unit tests (CI target)
#   runtime         toolchain + venv + static frontend, non-root, read-only friendly

ARG UBUNTU_IMAGE=ubuntu:24.04
ARG NODE_IMAGE=node:24-slim
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13

FROM ${UV_IMAGE} AS uv

# ------------------------------------------------------------------ frontend-build
FROM ${NODE_IMAGE} AS frontend-build
WORKDIR /src/frontend
COPY frontend/ ./
RUN if [ -f package.json ]; then \
        npm ci --no-audit --no-fund && npm run build; \
    else \
        mkdir -p dist && \
        printf '%s\n' '<!doctype html><html><head><meta charset="utf-8"><title>TraceLab</title></head>' \
            '<body><p>TraceLab API is running. The web client has not been built yet.</p></body></html>' \
            > dist/index.html; \
    fi

# ------------------------------------------------------------------ toolchain
FROM ${UBUNTU_IMAGE} AS toolchain
ENV DEBIAN_FRONTEND=noninteractive \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8
# util-linux provides prlimit, which applies the inferior's rlimits via GDB's exec-wrapper
# and wraps every valgrind run. libc6-dbg lets the stepper recognise glibc frames.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        gcc libc6-dev gdb valgrind libc6-dbg \
        python3 tini util-linux ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 1001 tracelab \
    && useradd --uid 1001 --gid 1001 --no-create-home --home-dir /nonexistent \
        --shell /usr/sbin/nologin tracelab

# ------------------------------------------------------------------ deps
FROM toolchain AS deps
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PYTHON=/usr/bin/python3 \
    UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /build
COPY backend/pyproject.toml backend/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project
COPY backend/src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable

# ------------------------------------------------------------------ test
FROM deps AS test-env
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-editable
COPY backend/tests ./tests
COPY backend/scripts ./scripts
# Run the suite as the unprivileged user, exactly like the runtime.
RUN chown -R tracelab:tracelab /build
USER tracelab
ENV HOME=/tmp \
    PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1

# Integration tests are not run here: build steps always use Docker's default seccomp
# profile, which refuses GDB's personality(ADDR_NO_RANDOMIZE), so addresses would not be
# deterministic. `make docker-test` runs them in this image under the runtime profile.
FROM test-env AS test
RUN ruff check . \
    && ruff format --check . \
    && mypy \
    && pytest -p no:cacheprovider -q -m "not integration"

# ------------------------------------------------------------------ runtime
FROM toolchain AS runtime
COPY --from=deps /opt/venv /opt/venv
COPY --from=frontend-build /src/frontend/dist /app/static
COPY --chmod=0755 docker/entrypoint.sh /usr/local/bin/tracelab-entrypoint
RUN install -d -o tracelab -g tracelab -m 0770 /sandbox/workspace
ENV PATH=/opt/venv/bin:$PATH \
    HOME=/tmp \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TRACELAB_WORKSPACE_ROOT=/sandbox/workspace \
    TRACELAB_STATIC_DIR=/app/static
USER tracelab:tracelab
WORKDIR /app
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s --start-period=15s --retries=3 \
    CMD ["python3", "-c", "import sys, urllib.request; r = urllib.request.urlopen('http://127.0.0.1:8080/api/health', timeout=2); sys.exit(r.status != 200)"]
# tini is PID 1: it reaps orphaned gdb/valgrind/inferior processes, and -g forwards
# signals to the whole process group so shutdown takes every child with it.
ENTRYPOINT ["/usr/bin/tini", "-g", "--", "/usr/local/bin/tracelab-entrypoint"]
CMD ["uvicorn", "tracelab.api.app:create_app", "--factory", \
     "--host", "0.0.0.0", "--port", "8080", "--workers", "1", \
     "--ws-max-size", "262144", "--timeout-graceful-shutdown", "10", "--no-server-header"]
