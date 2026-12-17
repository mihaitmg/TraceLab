# syntax=docker/dockerfile:1.7
#
# TraceLab image, built from the repository root (or with `make docker-build`):
#   docker build -f docker/Dockerfile --target runtime -t tracelab:latest .
#
# Stages:
#   frontend-build  Vite production bundle (typechecked with tsc -b first)
#   toolchain       gcc + gdb + valgrind + libc debug symbols + python + tini + prlimit
#   deps            locked runtime virtualenv (uv, no dev tools)
#   test-env        deps + dev tools + tests (debuggable: docker run tracelab:test-env ...)
#   test            runs ruff, mypy --strict and the unit tests (CI target)
#   runtime         toolchain + venv + static frontend + seccomp profile, non-root,
#                   read-only friendly: one container serves the whole application
#
# Architectures: every base image is multi-platform and no step names a CPU, so the
# image builds natively for linux/amd64 and linux/arm64 (Apple Silicon included). Run
# it on the architecture it was built for: under CPU emulation (QEMU, Rosetta) ptrace
# is unavailable, GDB cannot trace, and the entrypoint refuses to start.

ARG UBUNTU_IMAGE=ubuntu:24.04
ARG NODE_IMAGE=node:24-slim
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13

FROM ${UV_IMAGE} AS uv

# ------------------------------------------------------------------ frontend-build
# Static files are architecture-independent: build them once on the build host, so a
# cross-build (--platform linux/arm64 on an amd64 machine) never runs npm under QEMU.
FROM --platform=$BUILDPLATFORM ${NODE_IMAGE} AS frontend-build
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ------------------------------------------------------------------ toolchain
FROM ${UBUNTU_IMAGE} AS toolchain
ENV DEBIAN_FRONTEND=noninteractive \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8
# util-linux provides prlimit, which applies the inferior's rlimits via GDB's exec-wrapper
# and wraps every valgrind run. libc6-dbg lets the stepper recognise glibc frames.
# A mirror mid-sync can serve an index whose packages 404: retry with a fresh index.
RUN for attempt in 1 2 3; do \
        apt-get update \
        && apt-get install -y --no-install-recommends \
            gcc libc6-dev gdb valgrind libc6-dbg \
            python3 tini util-linux ca-certificates \
        && break; \
        [ "${attempt}" -lt 3 ] || exit 1; \
        echo "apt-get failed (attempt ${attempt}/3); retrying in 5 s" >&2; \
        sleep 5; \
    done \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 tracelab \
    && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /nonexistent \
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
# The integration tests link the same prebuilt allocator journal shim as the runtime.
RUN install -d -m 0755 /usr/lib/tracelab \
    && /opt/venv/bin/python -m tracelab.sandbox.alloc_shim --build /usr/lib/tracelab/alloc_journal.o
ENV TRACELAB_ALLOC_SHIM_OBJECT=/usr/lib/tracelab/alloc_journal.o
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
LABEL org.opencontainers.image.title="TraceLab" \
      org.opencontainers.image.description="DWARF-driven C execution and memory visualizer (GDB/MI, Valgrind Memcheck)" \
      org.tracelab.seccomp-profile="/usr/share/tracelab/seccomp.json"
COPY --from=deps /opt/venv /opt/venv
COPY --from=frontend-build /src/frontend/dist /app/static
COPY --chmod=0755 docker/entrypoint.sh /usr/local/bin/tracelab-entrypoint
# Seccomp is applied by the Docker daemon, not from inside the image; this copy lets the
# profile be recovered from the image alone:
#   docker run --rm --entrypoint cat tracelab:latest /usr/share/tracelab/seccomp.json
# (Created first: COPY --chmod would also give the new parent directory mode 0644.)
# The allocator journal shim linked into every trace binary (never into Memcheck audits)
# is compiled here, natively for the image's architecture, onto the read-only rootfs.
RUN install -d -o tracelab -g tracelab -m 0770 /sandbox/workspace \
    && install -d -m 0755 /usr/share/tracelab /usr/lib/tracelab \
    && /opt/venv/bin/python -m tracelab.sandbox.alloc_shim --build /usr/lib/tracelab/alloc_journal.o
COPY --chmod=0644 docker/seccomp/tracelab.json /usr/share/tracelab/seccomp.json
ENV PATH=/opt/venv/bin:$PATH \
    HOME=/tmp \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TRACELAB_WORKSPACE_ROOT=/sandbox/workspace \
    TRACELAB_STATIC_DIR=/app/static \
    TRACELAB_ALLOC_SHIM_OBJECT=/usr/lib/tracelab/alloc_journal.o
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
