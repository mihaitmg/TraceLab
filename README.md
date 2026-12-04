# TraceLab

Deterministic, DWARF-driven C execution and memory visualization platform.

TraceLab compiles C source with full debug symbols (`-g3 -O0`), traces execution
step by step through GDB/MI, audits heap leaks and memory errors with Valgrind
Memcheck, and renders stack arrays, 2D matrices, heap structs, pointer meshes and
graph topologies in real time.

> Status: clean-slate rebuild in progress — see [`docs/PROGRESS.md`](docs/PROGRESS.md).

## Repository layout

| Path        | Contents                                              |
|-------------|-------------------------------------------------------|
| `backend/`  | Python 3.12+ engine: GDB/MI transport, DWARF, analysis, API |
| `frontend/` | React + TypeScript visualizer                         |
| `docker/`   | Hardened multi-stage image, seccomp profile, compose  |
| `docs/`     | Architecture notes and progress log                   |

## Quick start

```bash
make setup      # install backend (uv) and frontend (npm) dependencies
make ci         # run every lint, typecheck, test and build gate
make dev        # backend on :8080 (auto-reload) + Vite on :5173; Ctrl+C stops both
```

`make dev` checks the toolchain, syncs the backend environment, installs frontend
packages when `node_modules` is missing or older than the lockfile, and keeps
per-session workspaces in `/tmp/tracelab-workspace` (override with
`TRACELAB_WORKSPACE_ROOT`; `DEV_BACKEND_PORT` moves the backend). Tracing needs a
Linux host with `gcc`, `gdb`, `valgrind` and `prlimit`; elsewhere use the Docker image.
