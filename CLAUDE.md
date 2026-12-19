# TraceLab — Engineering Constitution

## 0. Communication & Git Policy
- **Strict English Only:** Conduct all conversations, plans, code, comments, docstrings, docs, and Git commits exclusively in English.
- **Zero AI Attribution:** Never include `Co-Authored-By` trailers, watermarks, or AI/Claude attribution anywhere (commits, PRs, headers, comments, or docs).
- **Conventional Commits:** Use `<type>(<scope>): <summary>` (`feat`, `fix`, `refactor`, `perf`, `test`, `ci`, `docs`, `chore`). Work on descriptive branches (`feat/...`, `fix/...`, `perf/...`) off `main`. Keep `.claude/` gitignored (or ignore only `.claude/settings*.json` if versioning `.claude/rules/`).

---

## 1. Canonical Sources of Truth
Always read the relevant docs before making architectural or security changes:
- `README.md` — user-facing features, setup, and commands.
- `docs/architecture.md` — subsystem design, data flow, and wire protocol.
- `docs/security.md` — sandbox threat model, `seccomp`, `prlimit`, and container hardening.
- `docs/PROGRESS.md` — completed milestones and active roadmap.

---

## 2. Architecture & Strict Module Boundaries
Enforce unidirectional dependencies (top layers depend only on layers below; zero circular imports):
- **Backend (`backend/src/tracelab/`):**
  1. `api/` — FastAPI HTTP/WebSocket routes, guards, service wiring. **Zero** GDB/DWARF/Valgrind parsing.
  2. `trace/` — Execution orchestration, session registry, runner lifecycle.
  3. `inspect/` — Snapshot builder, pointer crawler, arrays, classifier, logical graph, real-time memory safety.
  4. `analysis/` | `dwarf/` | `heap/` | `gdb/` | `sandbox/` | `valgrind/` — Focused domain engines (`analysis/` MUST stay **pure**: no `gdb/`, `sandbox/`, or subprocess imports).
  5. `contracts/` + `config.py` — Pydantic wire models, schema export (`backend/build/contracts.schema.json`), and runtime settings. `contracts/` has **zero** internal imports.
- **Backend Scripts (`backend/scripts/`):** `dev.py` (supervisor), `export_schema.py`, `smoke.py`, `generate_demo_recordings.py`, `record_audit_fixtures.py`, `record_profile_fixtures.py`, `bench_trace.py`.
- **Frontend (`frontend/src/`):** `features/*` → `session/` & `components/` → `api/` & `lib/`. No raw `fetch`/`WebSocket` calls inside leaf UI components.
- **Decomposition & Code Hygiene:** Split files exceeding ~400–500 lines along cohesive boundaries, never by line count alone. Documented single-file exceptions: `gdb/ext/tracelab_gdb.py` (sourced into GDB as one stdlib-only file) and `sandbox/shim/alloc_journal.c` (one translation unit sharing file-`static` journal state). Whenever touching a module, remove unused imports, dead code paths, and stale comments.

---

## 3. Global Engineering Invariants
- **Zero Hardcoding:** Never hardcode C struct names, field names, or variable names. Infer all types, links, bounds, and index cursors dynamically from DWARF, lexical/syntactic analysis, and runtime topology.
- **Contract-First:** `backend/src/tracelab/contracts/` (Pydantic) is the single source of truth. Never hand-edit `frontend/src/api/contracts.gen.ts`. Run `make contracts && make contracts-check` after any schema change; bump `SCHEMA_VERSION` on semantic or breaking changes.
- **No Single-File Assumptions:** Index all new source analysis, breakpoints, diagnostics, and profiling data by `(source_file, line)` — never hardcode `target.c` as the only file.
- **Concurrency & Cancellation:** Every trace run uses a `run_id` / cancellation token. Backend must reap superseded or disconnected subprocesses immediately (zero zombies); frontend must ignore stale events from previous runs.
- **Error Transparency:** Never swallow exceptions (`except Exception: pass`). Map compile errors, timeouts, and crashes to structured wire contracts (isolate only expected GDB `^error` locally).
- **Dependency & Bundle Discipline:** Justify new `uv` / `npm` dependencies, monitor `vite build` output, and keep `backend/uv.lock` and frontend lockfiles synced.

---

## 4. Testing, CI/CD & Living Documentation
- **Mandatory Coverage:** Every feature or bug fix requires unit tests (`backend/tests/unit/`, `vitest`) and, where applicable, real compiled C integration fixtures (`backend/tests/fixtures/c/`). Never skip or weaken assertions to pass CI.
- **CI/CD & Build Parity:** Keep `Makefile`, `docker/Dockerfile`, `docker/compose.yaml`, `docker/seccomp/`, and `.github/workflows/ci.yml` in lockstep whenever adding native tools, linters, or test suites.
- **Zero Doc Drift:** Update `README.md`, `docs/architecture.md`, `docs/security.md`, and `docs/PROGRESS.md` in the same commit or milestone whenever behavior, contracts, or security boundaries change.

---

## 5. Verification Gates (Definition of Done)
A task is complete only after fresh verification evidence passes:
1. **Local CI Gate:** `make ci` (backend `ruff`, `mypy`, `pytest --cov`; frontend `tsc -b --noEmit`, `eslint`, `vitest`, `vite build`, `fe-build-demo`; `contracts-check`).
2. **Container & Hardening Gate** (required for `docker/`, `sandbox/`, `gdb/`, `valgrind/`, or `Makefile` changes):
   ```bash
   DOCKER_CONTEXT=default make docker-smoke TRACELAB_PORT=18080
   ```
3. **Browser Verification (Playwright MCP):** Verify all UI, Monaco editor, gutter marker, and visualizer changes live on `make dev` (console errors, layout, stepping, screenshots).
4. **Library Docs (Context7 MCP):** Query Context7 before upgrading or adopting non-trivial libraries (e.g., Monaco Editor, Cytoscape.js, Pydantic v2, Vite).
