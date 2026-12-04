# TraceLab Rebuild — Progress Log

| Milestone | Scope | Status |
|-----------|-------|--------|
| M0 | Monorepo scaffold, editorconfig, Makefile | ✅ |
| M1 | Backend foundation (uv/ruff/mypy/pytest, v2 contracts, MI value parsers, null guards, CI job) | ✅ |
| M2 | Lexical analysis (source index, declarations, scope filter, cursors, matrix access, buffer bounds, value origins) | ✅ |
| M3 | GDB engine (sandbox + rlimits, non-blocking MI transport, session, frame cache, into/over stepper) | ✅ |
| M4 | Inspection pipeline (DWARF types, heap lifecycle, arrays/graphs, logical projection, C fixture integration tests) | ✅ |
| M5 | Valgrind Memcheck audit (single pass: XML + xtree totals, truncation-tolerant parser, report renderer) | ✅ |
| M6 | FastAPI WebSocket + audit API, session registry | ⏳ |
| M7 | Hardened Docker image, seccomp, compose, docker CI job | ⏳ |
| M8–M11 | Frontend (shell, arrays, graph, audit view) | ⏳ |
| M12 | Documentation | ⏳ |

## Notes for later milestones

- The inferior runs on a private pty with stdin always redirected (`/dev/null` when no
  input is given). Program output is collected per step via `GdbSession.take_program_output()`
  and is ready to populate `stdout_delta`.
- Strict inferior rlimits are applied by `prlimit` through GDB's `exec-wrapper`; GDB itself
  runs under looser debugger limits (it needs >512 MiB of address space). The Docker image
  must ship `util-linux` (`prlimit`).
- A one-line infinite loop (`for (;;) n++;`) never completes an `-exec-next`; it surfaces as
  the step inactivity timeout rather than the step budget.
- `ScopeFilter.sync_call_stack()` runs once per user-visible stop (in `FrameInspector.collect`).
  `TraceEngine` calls `SnapshotBuilder.record_pending_frees()` before `Stepper.step()`.
- `TraceEngine.run()` is a synchronous generator. Closing it early (client disconnect)
  kills GDB and the inferior and removes the workspace; setting `cancel_event` makes the
  stream end silently. M6 must drive it from a worker thread and close it on disconnect.
- Integration fixtures live in `backend/tests/fixtures/c/` (AVL, Dijkstra, DSU array and
  node table, DP matrix, `int**` matrix, circular/doubly lists, quicksort, leak + UAF).
  `leak_and_uaf.c` is reusable for the M5 Memcheck tests.
- `run_memcheck(code, stdin, settings)` is synchronous and self-contained (own workspace,
  `audit-` prefix). Valgrind's text log is empty in `--xml=yes` mode, so heap totals come from
  `--xtree-memory-file` and `AuditResponse.log` is rendered by `valgrind/report.py`.
  `AuditResponse` gained `detail` (timeout/internal reason), `signal`, and per-diagnostic
  `occurrences`. M6 must run it in a worker thread under the same concurrency bound as traces.
