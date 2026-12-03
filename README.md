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
```
