# TraceLab Rebuild — Progress Log

**Status: rebuild complete (M0–M12.1), M13, M13.2, M13.5, M14, M15, M15.5, M16 and M17 done; M15.6 and M18–M23 planned.**
Every milestone from M0 to M15.5, plus M16 and M17, is done and verified; the roadmap for what follows is
[below](#roadmap).
The user-facing documentation is [README.md](../README.md), [architecture.md](architecture.md)
and [security.md](security.md); this log keeps the engineering notes behind each decision.

| Milestone | Scope | Status |
| --- | --- | --- |
| M0 | Monorepo scaffold, editorconfig, Makefile | ✅ |
| M1 | Backend foundation (uv/ruff/mypy/pytest, v2 contracts, MI value parsers, null guards, CI job) | ✅ |
| M2 | Lexical analysis (source index, declarations, scope filter, cursors, matrix access, buffer bounds, value origins) | ✅ |
| M3 | GDB engine (sandbox + rlimits, non-blocking MI transport, session, frame cache, into/over stepper) | ✅ |
| M4 | Inspection pipeline (DWARF types, heap lifecycle, arrays/graphs, logical projection, C fixture integration tests) | ✅ |
| M5 | Valgrind Memcheck audit (single pass: XML + xtree totals, truncation-tolerant parser, report renderer) | ✅ |
| M6 | FastAPI WebSocket + audit API, bounded session registry, JSON schema export | ✅ |
| M7 | Hardened Docker image, seccomp, compose, entrypoint, docker CI + smoke job | ✅ |
| M8 | Frontend scaffold, generated wire contracts, trace client, session store, editor, execution controls, I/O, inspector, presets | ✅ |
| M9 | Array & matrix visualizer (bars/cells, proven cursors, value-origin slots, step diffs, matrix `[row][col]` focus, `int **` and struct-owned buffers) | ✅ |
| M10 | Cytoscape pointer & logical graph visualizer (SVG memory cards, logical/physical views, topology-adaptive layouts with overrides, in-place reconciliation, grace window, freed/dangling/tcache styling) | ✅ |
| M10.1 | Live-testing fixes (graph camera framing, zoom controls, node inspector, rotating-tree topology, dark dropdowns, offline Monaco guard, aligned `int **` rows, DSU fill-phase edge, websocket test race) | ✅ |
| M10.2 | Graph canvas mount fix (Cytoscape's unlayered `position: relative` collapsed the Tailwind `absolute inset-0` container to 0px: invisible cards/edges, no pan/zoom/click), step auto-framing, strict SVG XML test | ✅ |
| M11 | Valgrind Memory Audit tab (client + store, summary cards, categorized diagnostics with stack traces, editor markers and click-to-jump, raw report drawer) | ✅ |
| M11.1 | Caller frames (wire `stack_frames.callers` + `ArraySnapshot.frame_depth`, clickable call stack, caller-scope arrays) and DSU root self-loops with vertex fields | ✅ |
| M11.2 | Crash fix for snapshots without caller-frame fields (blank screen entering `quick_sort()` against a stale backend), frame-aware array card keys, top-level ErrorBoundary | ✅ |
| M11.3 | Self-contained `make dev` (toolchain check, dependency setup, clean shutdown of both servers), wire schema v3 with a frontend version guard | ✅ |
| M11.4 | Real-time memory safety: per-line access analysis, live use-after-free / out-of-bounds warnings, dangling and tainted locals (wire schema v4), Locals hazard tags, live warning banner and editor gutter markers | ✅ |
| M11.5 | Cross-platform portability: native linux/amd64 + linux/arm64 image, LF-only checkouts, address-space windows measured from the kernel, entrypoint ptrace/ASLR probes, `docker-run` / `docker-stop` / `docker-save` targets and offline archive, CI on `rebuild` running the make targets with a native arm64 leg | ✅ |
| M12 | Documentation (README overview, quickstart for `make dev` / `make docker-run` / `make docker-save`, hazard diagnostics, shortcuts and security highlights; `docs/architecture.md`; `docs/security.md`), prototype exports deleted, full verification | ✅ |
| M12.1 | CI fixes: environment-aware AVL wall-clock budget, memoised DWARF field shapes, Docker job decoupled from the native jobs (no more unexpanded `Docker ${{ matrix.arch }}`), `rebuild` branch retired | ✅ |
| M13 | Debugger-grade editor & navigation (frontend only, wire schema unchanged): complete C theme, gutter breakpoints with continue / reverse continue / run to cursor over the recording, scrub-synced heatmap and dimmed unreached blocks, inline and hover values, bitwise / IEEE 754 inspector in Locals, versioned export / import of recordings | ✅ |
| M13.2 | C IntelliSense (frontend only, wire schema unchanged): offline scope-aware completions for members, locals, user symbols, a 447-symbol libc catalog (ISO C99/C11, POSIX `<strings.h>` and string/I/O extensions), keywords, snippets, directives and headers; signature help; static declaration hovers behind runtime values | ✅ |
| M13.5 | Static demo for GitHub Pages (wire schema unchanged): a `VITE_DEMO_MODE` build under a configurable base path that replays committed, engine-generated recordings of every preset through the M13 import path, with every backend action disabled and explained; a multi-structure showcase preset (graph, freed queue nodes, DP matrix, recursion) proven by trace and Memcheck tests; a deterministic recording generator; a Pages workflow | ✅ |
| M14 | Live leak detection & heap accounting (wire schema v5): a `leak` warning on the line that drops the last reference to a tracked block, leaked cards, per-step `HeapStats` with a timeline heap strip and readout, a Memcheck-style exit report, Valgrind aux stacks, a Callgrind reader and an allocation-sites table with an editor *Allocations* heat, v4 recordings upgraded on import | ✅ |
| M15 | Exact allocation tracking (wire schema v5): a link-time allocator journal shim records every allocation, free and ownership-transfer call the user's code makes with its exact size and site line, read at each stop with no GDB round trip; M14's syntactic capture and line-level exactness gates removed; blocks a library may retain pinned, threads and thread-locals give sticky `inconclusive` | ✅ |
| M15.5 | In-GDB Python extension & recording windows (wire schema v6): a `gdb.MICommand` extension reads every frame's variables and the struct closure of the pointer crawl in one MI command each, and spills full journal laps (ABI v2) so no allocation is lost; server-side recording windows run natively to a start `{line, hit}` and after a stop bound, with the heap ledger exact across the skipped spans, hatched timeline caps, "lost before the window" accounting and v5 recordings upgraded on import | ✅ |
| M15.6 | Unions, bitfields, `*(p + i)` accesses and a unified byte view (wire schema v7) | ⏳ |
| M16 | Callgrind deterministic profiler (wire schema v6, unchanged): an on-demand `POST /api/profile` runs the program under Callgrind from `main`, with exact self and inclusive `Ir` per function and per line (exact under mutual recursion), an optional simulated cache with a fixed geometry always labelled as simulated, a *CPU & cache* tab with sortable function and hot-line tables, and a CPU heat mode in the editor | ✅ |
| M17 | Unified analysis report (frontend only, wire schema v6 unchanged): one *Export report* dialog with per-section status badges, a sequential trace → audit → profile auto-run through the existing stores with progress and cancel, an executive summary, methodology and reproducibility facts (SHA-256, version, compiler flags, simulated cache geometry), trace, audit and CPU & cache analytics with honest *Recorded-stop coverage* and *Simulated* labels, technical appendices, and client-side PDF (print), HTML, LaTeX, Markdown, CSV (stored ZIP), JSON and SARIF 2.1.0 exports | ✅ |
| M18 | Optimization-level profiling (`-O2` / `-O3` for Callgrind only) and A/B comparison of two profiles | ⏳ |
| M19 | Weighted call graph with hot-path highlighting from `main` | ⏳ |
| M20 | Multi-file C programs (`.c` + `.h` tabs compiled into one binary) | ⏳ |
| M21 | Struct layout and padding inspector from DWARF | ⏳ |
| M22 | Read-only disassembly view correlated with the editor and Callgrind costs | ⏳ |
| M23 | Live compiler diagnostics while editing (`POST /api/check`, `gcc -fsyntax-only`) | ⏳ |

## Roadmap

Locked on 2026-12-06 after the post-M12 architecture review. Each milestone ships on its
own branch off `main` and is verified by `make ci` plus a Playwright MCP pass on
`make dev`. M13's design is documented in [architecture.md §5.7–5.8](architecture.md#57-editor-overlays),
M13.2's in [§5.9](architecture.md#59-c-intellisense), M13.5's in
[§5.10](architecture.md#510-static-demo-mode), M14's in
[§3.8](architecture.md#38-heap-lifecycle), [§3.10](architecture.md#310-live-leak-detection),
[§3.11](architecture.md#311-valgrind-memcheck-pipeline) and [§4](architecture.md#4-wire-contract-v6),
M15's in [§3.3](architecture.md#33-execution-pipeline), [§3.8](architecture.md#38-heap-lifecycle)
and [§3.10](architecture.md#310-live-leak-detection), M15.5's in
[§3.3](architecture.md#33-execution-pipeline), [§3.10](architecture.md#310-live-leak-detection),
[§3.12](architecture.md#312-in-gdb-extension) and [§4](architecture.md#4-wire-contract-v6),
M16's in [§3.13](architecture.md#313-valgrind-callgrind-profiler),
and their decisions in the engineering notes below. On 2026-12-10 M15 was re-scoped to the allocator journal alone
(wire schema v5); the In-GDB Python extension and recording windows moved to M15.5.

**M13 — Debugger-grade editor & navigation** (frontend only, no schema change)

1. Complete Monaco C theme token rules: preprocessor directives and include paths,
   operators and punctuation, identifiers, and type keywords.
2. Gutter breakpoints and navigation over the recorded trace: continue to the next
   breakpoint, reverse continue, run to cursor (`navigation.ts`, execution bar, shortcuts).
3. Scrub-synced execution heatmap drawn in the gutter (never a whole-line tint, so it
   cannot clash with the active-line or hazard decorations), plus dimming of blocks with
   no recorded stop.
4. Inline values at the end of the active line and hover values for variables at the
   current step (Monaco hover provider).
5. Bitwise / IEEE 754 popover for integers (BigInt for 64-bit) and floats/doubles in
   Locals.
6. Export / import of recorded traces as versioned, self-contained JSON whose loader
   M13.5 reuses unchanged.

**M13.2 — C IntelliSense, autocomplete & signature help** (frontend only, no schema
change; added after M13)

1. A Monaco-free C symbol index built from the `cLexer.ts` tokens and the `codeBlocks.ts`
   brace spans: directives, aggregates, enums, typedefs, functions and scoped variables,
   tolerant of half-typed code and memoized per `(file, code)`.
2. Ranked completions: members after `.` / `->`, locals and parameters in scope, user
   symbols, a libc catalog of 447 symbols over 16 headers, keywords, snippets, directives
   and standard headers.
3. Signature help for user functions, function-like macros and libc.
4. A static declaration hover behind the runtime hover value.

**M13.5 — Static demo** ✅ (done). Read-only preset replay for GitHub Pages built on the
M13 recording format and loader; kept out of M13 to keep that milestone small. Shipped
with a showcase preset that exercises every visualizer, a generator that records every
preset with the real engine, and a Pages workflow that forks can reuse as is.

**M14 — Live leak detection & heap accounting** ✅ (done; wire schema v5)

- A real-time `leak` memory warning on the line that drops the last reference to a block,
  reported only when the pointer crawl was complete.
- Timeline heap track and a per-step heap summary.
- A Callgrind-format parser and an allocation heatmap from the `xtmemory.kcg` file every
  audit already writes.
- Valgrind auxiliary stacks (`allocated at` / `freed at`) parsed into frames.
- Out-of-bounds verdicts stay strictly on *proven* sizes: glibc chunk-header usable sizes
  are **not** used. Exact sizes come from M15's allocator journal.

**M15 — Exact allocation tracking** ✅ (done; wire schema v5)

- A small C shim linked into trace binaries with `-Wl,--wrap` (never into the Memcheck
  binary) journals the user's allocator and ownership-transfer calls into a presized,
  `MAP_SHARED` file; the backend replays it at each stop with `pread` on a descriptor
  it opened before the program ran, with zero MI commands.
- Exact requested sizes and call-site lines for every block the user's code allocates,
  including `strdup`, `getline`, `asprintf`, `realpath`, `return malloc(...)` and
  allocations passed as arguments; libc-internal allocations are never seen.
- M14's syntactic capture (`AllocationTracker`, `record_pending_frees`) and its
  line-level exactness gates are removed; blocks a library may retain are pinned, and
  threads or thread-locals make leak checks `inconclusive` instead of off.

**M15.5 — In-GDB Python extension & recording windows** ✅ (done; wire schema v6)

- A stdlib-only `gdb.MICommand` extension driven through the existing tokenized MI
  transport: caller-frame variables without `--frame N`, a one-call pointer crawl,
  typed struct fields.
- Server-side recording windows: run natively to a breakpoint, then record; the M15
  journal already keeps the heap ledger exact for allocations made before the window
  (its records are replayed at the first recorded stop).
- Journal ABI v2: full laps are spilled into GDB through a never-stopping breakpoint, so
  a long fast-forward cannot overflow the ledger.

**M15.6 — Unions, bitfields and the byte view** (wire schema v7; split from M15.5 on
2026-12-12 to keep that PR reviewable)

- `union` and bitfield support, built on the extension's typed fields.
- `*(p + i)` accesses in `memory_access.py`.
- A unified byte view (struct layout, padding, raw bytes) delivered once per type through
  a session-scoped `session` event.

**M16 — Callgrind deterministic profiler** ✅ (done; wire schema v6 unchanged). Exact `Ir` per line and per function with a
cost table, reusing the M14 parser; an optional simulated cache with a fixed geometry
(`--I1` / `--D1` / `--LL`), always labelled as simulated. Refined on the same branch:
`bind_now` (`LD_BIND_NOW=1`, default on) keeps lazy-binding noise out of `main`, and the
*CPU & cache* tab gained ⓘ notes on every option, a scope / min-share / active-metric
filter bar (the metric also drives the editor's CPU heat), a cost breakdown and a
simulated access distribution, *Ir / call*, and source text in *Hot lines*.

**M17 — Unified analysis report export** ✅ (done; frontend only, wire schema v6
unchanged). Design in [architecture.md §5.11](architecture.md#511-analysis-report-export).

**Planned after M17** (proposed 2026-12-13; scope and order are not locked yet, and each
milestone gets its own design review before work starts)

**M18 — Optimization-level profiling & A/B comparison**

- An optional optimization level (`-O0`, `-O2` or `-O3`) for the Callgrind profile only,
  so instruction and cache figures reflect realistic code generation instead of
  unoptimized stack traffic. GDB traces keep `-O0 -fno-inline`, which the line-accurate
  stepping and locals depend on.
- A side-by-side comparison of two runs (row-major against column-major traversal, or
  `-O0` against `-O2`) showing the deltas in `Ir`, `D1mr`, `DLmr` and peak heap. Cache
  deltas stay labelled *Simulated*.

**M19 — Weighted call graph & hot path**

- Expose the caller → callee records the Callgrind parser already reads (`CallCost`) on
  the wire as call edges, only when `call_graph_reliable` holds (never on arm64).
- Render them as a Cytoscape graph whose edges are weighted by `Ir` or by simulated
  cache misses, with the hottest path from `main` highlighted automatically.

**M20 — Multi-file C programs**

- A small set of `.c` and `.h` tabs compiled together into one binary, lifting the
  single-file ceiling for modular data structures and coursework labs. Source analysis,
  breakpoints, diagnostics and profiles are already keyed by `(source_file, line)`;
  the editor, recordings and the report's file mapping gain real multi-file support.

**M21 — Struct layout & padding inspector**

- A byte-offset layout of each user `struct` type read from DWARF: field offsets and
  alignment, compiler-inserted padding, and 64 B cache-line boundaries. It builds on
  M15.6's typed fields and byte view.

**M22 — Disassembly view**

- A read-only x86-64 / arm64 disassembly panel (`objdump -d -S`) mapped to source lines,
  correlated with the C editor and with Callgrind costs per instruction range. Most
  useful next to an `-O2` profile from M18.

**M23 — Live compiler diagnostics**

- A debounced `POST /api/check` runs `gcc -fsyntax-only -Wall -Wextra
  -fdiagnostics-plain-output` on the workspace while the user types, on a lightweight
  semaphore of its own so checks never take a GDB or Valgrind session slot. No binary is
  produced or run, and the compiler keeps its sandbox limits. Every error and warning
  shows at once as editor squiggles (`monaco.editor.setModelMarkers`) and in a Problems
  list, instead of one compile failure per *Run*. Linker errors still surface on *Run*.
- It reuses the structured `-fdiagnostics-plain-output` parser introduced in M20.
- Preferred over `clangd` for now: no extra toolchain in the Docker image, exact parity
  with the GCC build that runs the program, and no overlap with the client-side C
  IntelliSense and hover providers, which keep working in the static demo (where the
  check is disabled). The `Diagnostic[]` → markers + Problems layer is independent of its
  source, so a `clangd` LSP could drive it later if full IDE features are ever wanted.

**Deferred:** registers. **Cut:** the file dependency and linkage graph. New source
analysis, breakpoints, diagnostics and profiling data are still keyed by
`(source_file, line)` so multi-file support (M20) stays possible.

**M17 follow-ups** (polish for a later cleanup PR, not a milestone)

- Compile a full `.tex` export with pdflatex and check its layout, in particular the
  8-column function table against the right margin.
- In the JSON export, omit or `null` the cache-miss fields when no cache was simulated,
  and `calls` / `inclusive` when `call_graph_reliable` is false.

## Engineering notes

- The inferior runs on a private pty with stdin always redirected (`/dev/null` when no
  input is given). Program output is collected per step via `GdbSession.take_program_output()`
  and is ready to populate `stdout_delta`.
- Strict inferior rlimits are applied by `prlimit` through GDB's `exec-wrapper`; GDB itself
  runs under looser debugger limits (it needs >512 MiB of address space). The Docker image
  must ship `util-linux` (`prlimit`).
- A one-line infinite loop (`for (;;) n++;`) never completes an `-exec-next`; it surfaces as
  the step inactivity timeout rather than the step budget.
- `ScopeFilter.sync_call_stack()` runs once per user-visible stop (in `FrameInspector.collect`).
  `TraceEngine` calls `SnapshotBuilder.record_pending_accesses()` before `Stepper.step()`;
  frees are replayed from the allocator journal at the next stop (M15).
- `TraceEngine.run()` is a synchronous generator. Closing it early (client disconnect)
  kills GDB and the inferior and removes the workspace; setting `cancel_event` makes the
  stream end silently. M6 must drive it from a worker thread and close it on disconnect.
- Integration fixtures live in `backend/tests/fixtures/c/` (AVL, Dijkstra, DSU array and
  node table, DP matrix, `int**` matrix, circular/doubly lists, quicksort, leak + UAF).
  `leak_and_uaf.c` is reusable for the M5 Memcheck tests.
- `compile_c()` appends `Settings.gcc_link_flags` (default `-lm`) after `target.c`, for
  traces and Memcheck audits alike. Without it, `<math.h>` calls on runtime values
  (`sqrt(i)`, `atan2(y, x)`) failed to link (`undefined reference to 'sqrt'`); only calls
  gcc folded to constants had worked. `libm_calls.c` covers both paths.
- `run_memcheck(code, stdin, settings)` is synchronous and self-contained (own workspace,
  `audit-` prefix). Valgrind's text log is empty in `--xml=yes` mode, so heap totals come from
  `--xtree-memory-file` and `AuditResponse.log` is rendered by `valgrind/report.py`.
  `AuditResponse` gained `detail` (timeout/internal reason), `signal`, and per-diagnostic
  `occurrences`. M6 must run it in a worker thread under the same concurrency bound as traces.
- API surface: `GET /api/health`, `POST /api/audit` (its hidden alias
  `/api/analyze/memory` is gone since the sandbox and API audit), `WS /ws/trace`, OpenAPI at `/api/openapi.json`. App factory:
  `tracelab.api.app:create_app` (`--factory`). WebSocket close codes: 1000 done, 1008 bad
  request/origin/start timeout, 1013 `ServerBusy`. Same-origin only unless
  `TRACELAB_ALLOWED_ORIGINS='["http://localhost:5173"]'`; the Vite dev proxy keeps same-origin.
- `TRACELAB_STATIC_DIR` makes the backend serve the built frontend at `/` (Docker runtime).
- `make contracts` runs `backend/scripts/export_schema.py` → `build/contracts.schema.json`
  (root `TraceLabContracts`, server models in serialization mode so defaulted fields are
  required). M8 wires `json-schema-to-typescript` to it.
- Docker: `make docker-test` (lint + unit tests in the build, then integration tests in
  `tracelab:test-env` under the runtime sandbox flags), `make docker-build`, and
  `make docker-smoke` (`TRACELAB_PORT=18080` if 8080 is taken). Integration tests cannot run
  inside `docker build`: build steps use Docker's default seccomp, which refuses GDB's
  `personality(ADDR_NO_RANDOMIZE)`. Under the default profile the stack is randomized and
  the address classifier's stack window no longer matches. `docker/seccomp/generate.py`
  regenerates `tracelab.json` from pinned upstream `moby/profiles` `seccomp/v0.3.0`.
- Frontend stack: React 19, TypeScript 6.0 (typescript-eslint supports `<6.1`; TS 7 is the
  native compiler and is not supported by the lint tooling yet), Vite 8 (Rolldown), Tailwind v4,
  Vitest + jsdom, zustand, Monaco bundled locally (`monacoSetup.ts`, no CDN loader).
- `make contracts` writes `backend/build/contracts.schema.json` (ignored) and regenerates
  `frontend/src/api/contracts.gen.ts` (committed); CI fails on drift (`make contracts-check`).
- `GraphNode` gained `freed_via` (`"free"` observed call / `"tcache"` allocator metadata) and
  `freed_by` (the `free()` pointer expression) for M10's freed-block styling.
- The trace client (`api/traceClient.ts`) delivers exactly one terminal event per run and
  synthesizes `ServerUnreachable` / `ConnectionLost` / `ProtocolError`; it reconnects with
  backoff only before the first snapshot (socket never opened, or `ServerBusy` 1013).
- Stepping is time travel over the recording: step over/out compare `call_stack` depth.
  Shortcuts: F10 over, F11 into, Shift+F11 out, Shift+F10 back, F8 play/pause, Ctrl+Enter run.
- The editor is read-only while a trace is loaded ("Edit source" clears it), so a stray
  keystroke never invalidates a long recording.
- Dev: the Vite proxy must forward `Host` unchanged (no `changeOrigin`), otherwise the
  backend's same-origin guard rejects the trace socket. `TRACELAB_BACKEND_URL` overrides the
  proxy target (default `http://127.0.0.1:8080`).
- Every preset in `frontend/src/presets/c/` was traced to completion by `TraceEngine` before
  shipping; rerun that check when a preset changes.
- Array view model (`features/arrays/arrayModel.ts`) is pure and name-agnostic: cursors come
  only from `active_indices`, loaded-from slots from `value_origins`, matrix focus from `access`.
  `src/test/fixtures/arraySnapshots.json` holds snapshots recorded from real preset traces.
- Graph visualizer modules (`features/graph/`): `graphModel.ts` (view selection, drawable edges,
  dangling = freed but still referenced by a local or a live block, 2-stop grace window computed
  from the recording), `topology.ts` (shape from structure only), `layouts.ts` (pure tidy tree,
  layered longest-path, list lanes, ring, `separate` anti-overlap guard with `MIN_RADIAL = 155`),
  `nodeSvg.ts` (cards/vertices), `cyRenderer.ts` (reconcile in one `cy.batch`, preset/cose layout),
  `useGraphCanvas.ts` (Cytoscape lifecycle). Deterministic layouts are applied through `preset`.
- Auto layout is smoothed by a majority vote over the recorded stops within ±2 (`smoothStrategy`):
  a rotating AVL tree briefly has the exact shape of a doubly linked list mid-insertion, and the
  neighbouring stops settle it. Rerun the strategy probe over the preset traces after changing
  `topology.ts` (every preset should only switch layout on real structural changes).
- `src/test/fixtures/graphSnapshots.json` holds snapshots recorded from the graph presets.
- Fixed (M10.1): while `dsu_nodes.c` filled its table, a fresh node's zeroed `id` was read as
  an adjacency-chain destination (`vertex-i → vertex-0`). The physical mesh omits self-loops,
  so `points_to_itself()` reads a head's own address from its pointer fields: a self-rooted
  head proves a direct vertex table, since adjacency-chain nodes never point at themselves.
- `int **` matrices keep `dimensions[0]` at the full row count; a slot whose row pointer is
  NULL, freed or unreadable is an empty row (`[]`), and an `access` into such a row is dropped.
  The frontend renders missing cells as dashed "not allocated or freed" slots.
- Graph camera: `fitViewport()` fits every element into the canvas area left free by the
  toolbar plus `BADGE_ALLOWANCE`, with `FIT_PADDING = 48` and no lower zoom clamp beyond
  `MIN_ZOOM = 0.02` (the old 0.35 clamp let large trees overflow). `useGraphCanvas` frames in
  `requestAnimationFrame` after `cy.resize()`, after every layout and container resize, unless
  the user panned or zoomed since. The visualizer is mounted per tab, so activating the tab is a
  fresh, framed canvas. Visualizer panels size with `min-h-0 flex-1`, never percentage heights.
- Topology: binary-typed, directed-acyclic shapes are trees (mid-rotation the caller's slot and
  the new subtree root both point at the rotated node). The topology chip uses the same ±2
  neighbour majority vote as the layout strategy (`neighbourShapes` + `majority`).
- `components/Dropdown.tsx` is the dark listbox used instead of native `<select>`;
  `:root { color-scheme: dark }` covers remaining native widgets. `useDismiss` handles
  outside-press/Escape for popups.
- Monaco is handed to `@monaco-editor/react` with `loader.config({ monaco })`; the bundle still
  contains the loader's unused default CDN path string, and `monacoSetup.test.ts` asserts the
  loader resolves to the local instance without injecting a script.
- Audit UI (M11): `api/auditClient.ts` (`POST /api/audit`, typed `AuditRequestError` kinds),
  `session/auditStore.ts` (one request at a time, last report kept with its source; `isStale`),
  `features/audit/auditModel.ts` (verdict, leak categories, heap balance, categories, user
  locations, editor markers) and `AuditPanel.tsx`. `session/editorStore.ts` carries line reveal
  requests (nonce per jump) to `CodeEditor`, which also draws audit markers while the editor
  holds the audited source. `src/test/fixtures/auditResponses.json` holds real Memcheck reports.
- Known backend gap: Valgrind auxiliary stacks (`Block was alloc'd at` / `free'd at`) are not
  parsed into `ValgrindDiagnostic`; the auxwhat line arrives without its frames.
- Dev smoke testing needs `TRACELAB_WORKSPACE_ROOT` outside Docker (the default `/sandbox` is
  the container tmpfs), and Vite binds `localhost` (IPv6 `::1` on some hosts).
- Fixed (M10.2): Cytoscape adds `__________cytoscape_container` to its container and injects an
  unlayered `.__________cytoscape_container { position: relative; }` rule. Tailwind v4 utilities
  live in `@layer utilities`, and unlayered rules beat layered ones, so a container styled
  `absolute inset-0` became `relative` with a 0px height: nothing drew, `fitCamera` bailed out,
  toolbar zoom pivoted on `y = 0`, and pointer events missed the canvas. The container is now
  `h-full w-full` inside an `absolute inset-0` wrapper; `GraphVisualizer.test.tsx` guards it.
  Never position a Cytoscape container with Tailwind position/inset utilities.
- Node styles keep `background-opacity: 0`: it applies to `background-color`, not the SVG image,
  so `1` would paint a box behind every card. The camera also refits on non-structural steps
  until the user pans or zooms.
- Caller frames (M11.1): `stack_frames.callers` lists every suspended user frame (outermost
  first) with its call-site line and scope-filtered locals. `FrameInspector` serves them from the
  per-depth cache and re-reads only address-taken locals (`address_taken_names`) through their
  address, so GDB never selects another frame. A caller's cursors and matrix access are
  evaluated in frame 0 after `bind_to_scalars` substitutes that caller's integer locals; any
  other identifier makes the expression unevaluable rather than resolved in the wrong frame.
- `ArraySnapshot.frame_depth` is the `call_stack` index of the frame holding the array (for
  `g->adj`, the nearest frame holding `g`). The frontend groups arrays by it
  (`groupArraysByFrame`); `session/frames.ts` owns frame scopes, per-activation diffs, and the
  call stack pick (`selectedFrame` = depth + function), which lapses once that caller is the
  leaf again or has returned.
- DSU roots (M11.1): logical self-loops are kept only for a root's explicit self-reference
  (`n->parent = n`, `parent[i] == i`); the backend drops every other one, so the frontend draws
  every loop it receives (above the node, `edge[?loop]`). Topology and layouts ignore loops via
  `simpleEdges`. Direct vertex tables carry their blocks' scalar fields; only the field mirroring
  the slot index (`identity_field`) is left out of the vertex summary.
- Headless Cytoscape does not route edges: a loop's bounding box collapses onto its node centre.
  `cyRenderer.test.ts` stubs the collection prototype's `renderedBoundingBox` to test
  `badgeAnchors` lifting badges above a loop.
- New fixtures: C `matrix_min_path.c` and `out_params.c`; recorded `matrix_min_inside` (arrays)
  and `dsu_roots_initialised` (graph). `src/test/arrayFixtures.ts` loads the array snapshots.
- Fixed (M11.2): a backend still running pre-M11.1 code (not restarted after an update) sends
  snapshots without `stack_frames.callers` / `frame_depth`. At the first stop with a caller frame
  (step 3 of Quicksort, entering `quick_sort()`), `scopeAt` threw on `callers.find` and, with no
  error boundary, React unmounted the app into a blank screen. Read those fields only through
  `callerFrames()` / `arrayDepth()` in `session/frames.ts` (missing = no caller scopes, array
  owned by the leaf); `withoutCallerFields()` in `src/test/builders.ts` builds such snapshots.
  The wire schema version was not bumped for these fields, so the frontend cannot tell a stale
  backend apart; restart the backend after pulling backend changes.
- `components/ErrorBoundary.tsx` wraps `<App />` in `main.tsx`: a render exception shows the
  error and component stack; "Reset view" calls `traceStore.reset()` (the code is kept).
- Array cards are keyed `frame_depth:name:kind`. Each frame's arrays render under their own
  section, so recursive parameter names (`arr` at depths 1 and 2) never share a parent today.
- Wire schema version: bump `SCHEMA_VERSION` (backend `contracts/snapshot.py`, frontend
  `api/contracts.ts`) whenever a snapshot field is added, removed or changes meaning. The
  frontend refuses any other version with a `SchemaMismatch` failure, so a backend left on
  older code is reported instead of rendered. v4 added `memory_warnings` and the frames'
  `hazards`. Recorded test fixtures may predate a field: read new fields defensively
  (`callerFrames`, `memoryWarnings`, `scopeAt` hazards).
- Fixed (M11.4): `parse_declaration` split a lone identifier into a type and a name
  (`total = 0` declared `otal` of type `t`; `dist[v] = …` declared `ist`). A declarator
  name must now be separated from its type by whitespace or `*`.
- Memory safety (M11.4): `analysis/memory_access.py` turns one cleaned line into its
  dereferences (`p->f`, `*p`, `a[i]`, nested chains: base, read/write, the plain local
  receiving a read), the plain variables it assigns, and its allocations with a
  side-effect-free size. `sizeof` operands and `&p->f` / `&a[i]` are not accesses.
- `inspect/memory_safety.py` (`MemorySafetyMonitor`): `TraceEngine` calls
  `SnapshotBuilder.record_pending_accesses()` before `record_pending_frees()`, so the
  accesses of the line about to run are judged against the pre-step state (heap ledger,
  proven bounds); the next snapshot reports them as `memory_warnings` (`line` is the
  access line, not the stop's line) and taints the receiving local (`uaf_read` /
  `oob_read`) until a line run in that frame assigns it again or the frame returns.
  `dangling` is recomputed every stop from pointer values (FREED, tcache-detected or
  PURGED blocks). Leaf values come from the frame's variables, so `p->f` and `a[i]` cost
  no GDB round trip; nested bases are evaluated level by level, never on NULL (the AVL
  trace costs about 8% more time).
- Out-of-bounds needs a proven length: DWARF dimensions (stack and global arrays, struct
  members, matrix rows, through `->` / `.` paths typed by `TypeResolver`) or the byte size
  of a `malloc` / `calloc` / `realloc`, evaluated just before it ran and stored by
  `BufferBoundsInferer.record_allocation()`. Inferred buffer lengths (`remember`, `infer`)
  never declare an access out of bounds. A released address handed out again by an
  allocation is dropped from the heap ledger (`HeapLedger.forget`), so its new owner is
  not dangling.
- Known limits: verdicts are delivered by the next snapshot, so an access on the last
  line before exit, or one that crashes the program, is not reported live (the Valgrind
  audit still reports it). Accesses are judged before the line's own `free()` calls take
  effect, so `free(p); x = p->v;` on one line is missed. Pointer arithmetic (`*(p + i)`),
  interior pointers and casts of expressions are not followed.
- Frontend: `features/safety/memorySafety.ts` (warning text, gutter markers, hazard
  badges), `MemoryWarningBanner.tsx` (overlay at the bottom of the editor, click to jump)
  and `CodeEditor` `safetyMarkers` (`tl-safety-uaf-*` / `tl-safety-oob-*`). Locals rows
  carry `data-hazard`. `src/test/fixtures/safetySnapshots.json` holds snapshots recorded
  from `leak_and_uaf.c` and the backend's `out_of_bounds.c`.
- Portability (M11.5): the image names no CPU anywhere and builds natively for
  `linux/amd64` and `linux/arm64`. `frontend-build` runs on `$BUILDPLATFORM` (static
  output), so `make docker-build DOCKER_PLATFORM=linux/arm64` never runs npm under QEMU.
  An image only traces on the architecture it was built for: QEMU and Rosetta provide no
  ptrace. The entrypoint therefore refuses to start when `gdb` cannot run a probe binary,
  and warns when `setarch -R` fails (container started without the TraceLab seccomp
  profile, so addresses are randomized).
- Address windows (M11.5): `heap/address_space.py` no longer hardcodes the x86-64
  `0x7f…` range. `AddressLayout(user_top)` places the rejected library/mmap window and
  the top-of-stack allowances below the end of the user address space, which
  `host_layout()` reads once from the `[stack]` line of `/proc/self/maps`, rounded up to a
  power of two (2**47 on x86-64, 2**48 or 2**39 on arm64; `platform.machine()` fallback).
  The x86-64 values are unchanged. The classifiers take an optional `layout`; tests pin
  one so they pass on any host.
- Docker targets (M11.5): `docker-build` (`tracelab:latest`, `TRACELAB_IMAGE` overrides),
  `docker-run` (builds, `up --wait --wait-timeout 120`, prints the URL), `docker-stop`,
  `docker-save` (`docker/save-portable.sh` → `dist/tracelab-portable.tar.gz`: image tar,
  `compose.yaml`, `seccomp/tracelab.json`, `.env` with image and port, `README.txt` with
  the platform and the extract / `docker load` / `docker compose up` steps), and
  `docker-smoke`, which now builds first. `compose.yaml` has no `build:` section and
  `pull_policy: never`, so the same file runs in the repository and in the archive;
  `TRACELAB_CPUS` / `TRACELAB_MEMORY` shrink the caps for small Docker Desktop VMs; the
  port stays bound to `127.0.0.1`. The runtime image also carries the profile at
  `/usr/share/tracelab/seccomp.json` (seccomp is applied by the daemon, so compose still
  passes it). `.gitattributes` forces LF on every text file.
- Smoke test (M11.5): also fetches `index.html` and every bundled asset, checks
  `Seccomp: 2`, that `personality(ADDR_NO_RANDOMIZE)` is allowed (only the TraceLab
  profile permits it), and that the bundled profile matches `docker/seccomp/tracelab.json`.
  It caught a BuildKit gotcha: `COPY --chmod=0644` gives the parent directories it creates
  the same mode, so `/usr/share/tracelab` was untraversable; the directory is now created
  first.
- Verified (M11.5): `make ci`; `make docker-test` and `make docker-smoke` on a native
  amd64 Docker Engine; `make docker-save` loaded into a separate Docker Desktop engine
  and started from the extracted folder passes the full smoke test; a `linux/arm64`
  cross-build contains the toolchain, the venv, the static frontend and the profile, and
  under QEMU its entrypoint refuses to start with the emulation message. Tracing on real
  arm64 hardware is covered only by the CI arm64 leg.
- CI (M11.5): pushes to `main` and `rebuild`, pull requests and manual dispatch. The
  docker job runs `make docker-test`, `make docker-smoke` and `make docker-save` (no more
  `build-push-action` / GHA layer cache: each run builds from scratch, exactly like a local
  run). An arm64 leg on `ubuntu-24.04-arm` runs for public repositories only (hosted arm64
  runners are not offered to every private one).
- Local Docker Desktop caveat (found in M11.5): its DNS proxy (`192.168.65.7`) can return
  every record twice when the host lists several nameservers. `files.pythonhosted.org`'s
  AAAA answer then exceeds 512 bytes, and musl's `getaddrinfo` (the static `uv` binary,
  Alpine) fails with `Try again` while glibc resolves it, so an uncached `uv sync` step
  fails. Building with `--add-host files.pythonhosted.org=<a Fastly IPv4>` or on a native
  Docker Engine avoids it; it is a host network issue, not an image issue.
- Documentation (M12): `README.md` (overview, architecture summary, the three ways to run
  it, hazard diagnostics, shortcuts, security highlights, make targets, configuration,
  known limits), `docs/architecture.md` (backend pipelines, wire contract v4, memory-safety
  analyzer, frontend stores, array model, graph layout engine) and `docs/security.md`
  (threat model, seccomp, `prlimit`, container hardening, session registry, residual
  risks). Update them together with any change to the wire contract, budgets, limits or
  sandbox flags: they quote the defaults from `config.py`, `compose.yaml` and the
  seccomp profile.
- Seccomp wording (M12): the profile's only TraceLab rule is
  `personality(ADDR_NO_RANDOMIZE)`. `arch_prctl` (amd64/x32) and `ptrace` (kernel >= 4.8)
  are upstream rules kept unchanged; `security.md` explains why both matter.
- Residual risks recorded in `security.md`: no authentication, outbound network access
  from submitted programs (default bridge network, `AF_INET` sockets allowed), no
  isolation between concurrent sessions (one UID, one container), and the shared kernel.
- The prototype's source exports were deleted at M12, their ignore rules removed, and
  `CLAUDE.md` now points at the specification and `docs/` instead; a case-insensitive
  `git grep` for their file-name prefix returns nothing.
- Verified (M12): `make ci` (ruff, `mypy --strict` over 100 files, 487 backend tests at 90%
  coverage, ESLint, `tsc`, 317 Vitest tests, Vite build, no contract drift) and
  `DOCKER_CONTEXT=default make docker-smoke TRACELAB_PORT=18080` on a native amd64 Docker
  Engine (health, 6 bundled assets, AVL trace of 1948 steps in 4.8 s, deterministic heap
  addresses, Memcheck audit, hardening, no leftover processes).
- Fixed (M12.1): on GitHub's `ubuntu-24.04` runner the AVL trace took 10.99 s under
  `make be-test` against a fixed 10 s assertion. Below Python 3.14, coverage measures
  branches with the `ctrace` core (a `sys.settrace` tracer on every Python call; only
  3.14+ defaults to the cheaper `sysmon` core), and the runner's system Python is 3.12.
  That nearly doubles the trace: 4.7 s plain, 8.3 s under `COVERAGE_CORE=ctrace` on a
  developer machine. The budget is now 20 s, or 25 s when `CI`
  is set or a tracer / coverage monitor is active (`sys.gettrace()`,
  `sys.monitoring.get_tool(COVERAGE_ID)`); pytest-cov 7 no longer exports
  `COV_CORE_SOURCE`. `make docker-test-int` forwards `CI` into the container.
- Profiling (M12.1): per-line analysis was already memoised (`analyze_line` is an
  `lru_cache`); the repeated pure work was the crawler asking `TypeResolver.field_shape`
  for every field of every node at every step (232k calls, 464k `strip_qualifiers` regex
  passes for a handful of spellings). `field_shape` now memoises the part its declared
  type decides (the value fallback still runs per call) and `strip_qualifiers` is an
  `lru_cache`: about 8% off the plain trace (4.3 s) and 10% under ctrace coverage (7.5 s).
  What remains is runtime-value parsing (MI records, addresses, scalars) and pygdbmi's
  eager debug formatting (1.65M `logging.debug` calls), none of it memoisable per line.
- Fixed (M12.1): the Docker job had `needs: [backend, frontend]`, so the failing backend
  job made GitHub skip it before expanding the matrix, and the UI showed the raw
  `Docker ${{ matrix.arch }}` name. It now has no `needs:` and no job-level `if:` (the
  image build repeats the lint and tests) and starts in parallel; the arm64 leg is still
  dropped for private repositories by the matrix expression itself. CI triggers on `main`
  pushes and pull requests only; the `rebuild` branch was deleted after it was confirmed
  identical to `main`.
- Verified (M12.1): `make ci` (488 backend tests at 90%, 317 Vitest tests), actionlint on
  `ci.yml`, and `make docker-test` with `CI=true` on a native amd64 Docker Engine (429
  unit tests in the build, 59 integration tests in the hardened sandbox).
- Editor layers (M13): each decoration layer owns its Monaco channels (whole-line
  background, a fixed glyph lane, the line-decoration strip, text opacity, injected text),
  and `decorations.test.ts` asserts every builder's channel set. Glyph lanes are fixed
  (Left = breakpoints, Center = diagnostics, Right = execution arrow) and an empty
  reservation decoration keeps all three alive. Playwright C confirmed the primary design,
  so the fallback (diagnostics and arrow sharing one lane) was not needed: the glyph
  margin stays 54 px and the text starts at 108 px at step 1, at a warning stop and while
  adding or removing a breakpoint, with the breakpoint, the safety triangle and the arrow
  at x = 0, 18 and 36.
- Breakpoint semantics (M13): navigation works on *arrivals* (first stop, a new
  activation, or a different line than the activation was last seen on), so a callee
  returning mid-line is not a hit and a breakpoint in a recursive function stops once per
  activation and loop back-edge (quicksort, line 24: 11 stops, depths 2–5). Continue
  without a further hit goes to the last frame, as VS Code runs to completion; run to
  cursor with no arrival does not move and the button gives the reason.
- `(file, line)` seam (M13): breakpoints, heat, unreached ranges and run-to targets are
  `SourceLocation { file, line }`. The editor buffer is `workspace.sourceName` (default
  `main.c`, persisted as an additive field of `tracelab.workspace.v1`); a frame's
  `source_file` is a sandbox path and reaches the buffer only through a `FileMapper`
  (`singleSourceMapper`, since requests carry one source). Multi-file workspaces need a new
  mapper, not new overlays.
- Monaco behaviour found in M13: `setValue` destroys decorations and the React wrapper
  syncs `value` with a full-range edit (or a flush when read-only), so breakpoint lines are
  never read back from decorations but remapped by the pure `remapLines`. A flush that
  lands in the same frame as an option change (importing a recording turns the editor
  read-only and swaps the code at once) left the line-number margin one row out of step
  with the text after a run, an edit and a preset switch, so a click on label 15 set a
  breakpoint on line 14; `CodeEditor` calls `editor.layout()` on every flush. Bracket-pair
  colorization is a text-model option in standalone Monaco (the editor option never
  reaches the model) and overrode the theme's punctuation colour, so it is disabled on the
  model. Injected text renders spaces as U+00A0.
- Bit inspector (M13): `stack_frames.locals` has no C types, so the inspector opens only
  for finite numbers, defaults by value shape (integral → int32 if it fits signed or
  unsigned 32-bit, else int64; otherwise float64), always offers int8–int64 and
  float32/64, says "C types are not part of the recording", and warns on values that do
  not fit, fractions shown as integers, integers beyond 2^53 and float32 rounding. Decimal
  expansions are exact (BigInt). It expands inline under its Locals row, because the
  288 px column would put a popover over the call stack, and it closes on Escape, its
  close button or its value, never on a press elsewhere, so stepping by mouse keeps it.
- Recording format v1 (M13): `format: "tracelab.recording"`, `version: 1`,
  `schema_version: 4`, one source today in a `sources` array, frames verbatim, the
  terminal event, at most 64 MiB. `parseRecording` checks size, JSON, format, version,
  schema version, the envelope, every frame's top-level shape (including every caller's
  locals and hazards) and the terminal event, and names the first faulty field; unknown
  envelope keys are dropped. The live store now keeps the `terminal` event so an export
  carries it, and `origin` tells a loaded recording ("Imported · N steps") from a live run.
  M13.5 reuses `parseRecording` and `traceStore.load` unchanged (it did).
- M14 candidate, not decided (M13): sending each local's C type on the wire would let the
  bit inspector's default width be proven instead of chosen.
- Browser verification (M13) ran Playwright directly (`playwright-core` with the
  installed Chromium, headless, 1440×900): the Playwright MCP server on the development
  machine is configured for the `chrome` channel, which is not installed. The same
  checklist (theme, breakpoints and navigation, glyph lanes, heatmap, unreached blocks,
  inline and hover values, bit inspector, export / import, console) passed 70/70 checks.
- Bundle (M13): `monaco-*.js` 3,399,599 B, unchanged (no Monaco feature added);
  `index-*.js` 429,331 B, +33,046 B (+8.3 %) over M12's 396,285 B for the lexer, the
  overlays, the bit inspector and the recording format. No dependency was added.
- Verified (M13): `make ci` on M13 rebased onto M12.1 (ruff, `mypy --strict` over 100
  files, 488 backend tests at 90% coverage, unchanged from M12.1; ESLint, `tsc`, 483 Vitest
  tests in 50 files, Vite build, no contract drift, wire schema still v4) and the
  Playwright checklist above. The container gate does not apply: M13 changes nothing under
  `docker/`, `backend/` or the `Makefile`.
- Monaco contributions (M13.2): the editor is assembled from selected Monaco features and
  had no suggest or parameter-hints widget, so `monacoSetup.ts` adds exactly three
  imports: `editor/contrib/suggest/browser/suggestController` (the suggest widget and its
  commands), `features/parameterHints/register` and `features/snippet/register` (snippet
  completions such as `include <$0>`). `features/suggest/register` looks like the obvious
  module but registers inline completions only, so it is not imported.
  `monacoSetup.test.ts` builds a real editor in jsdom and asserts the three contributions.
  Context7 had no API detail for Monaco 0.58.0, so `CompletionItem`,
  `InsertAsSnippet`, `SignatureHelpResult`, the tuple form of `ParameterInformation.label`
  and the `hideSuggestWidget` / `closeParameterHints` commands were checked against the
  installed `editor.api.d.ts` and sources.
- Declaration heuristics (M13.2): beyond `; , = [`, an identifier type followed by a name
  also accepts `(` (so `Node *make(int v) {` without a storage class is a function) and
  `:` (typedef-typed bit-fields). A function pointer's base type is its pointer text, so
  `fp->` never offers the return type's members. File scope tries a declaration at every
  token, function bodies only at statement starts. Prototypes and definitions are both
  indexed; completions, signature help, hover and receiver typing all take the definition
  through `functionNamed`, so a textbook layout (unnamed prototypes above `main`, definitions
  below) still shows parameter names. A local becomes visible after the end of its
  name, so `int cu` never suggests `cu` itself. Tags are a separate namespace from
  ordinary names, so `DNode` can be offered both as a struct tag and as a typedef.
- Signature help scope (M13.2): the final review found the help hidden inside string
  arguments (`printf("‸")`), because it was suppressed outside code; it is now hidden only
  in comments. It also popped up for the function being declared (`void insert(int key, ‸`
  showed `insert`'s own half-typed prototype), so outside function bodies only
  function-like macros are looked up (`int grid[MAX(4, ‸` still gets help).
- Signature help documentation (M13.2 follow-up): a macro's `#define` line reached Monaco
  as raw Markdown, so `#define CUBE(x) ((x)*(x)*(x))` lost its stars to emphasis. It is now
  a C code block whose fence outlasts any backtick run (`markdownC`, shared with the
  hover), and libc descriptions are escaped like the hover's prose.
- Pointer-to-array declarators (M13.2 follow-up): `int (*p)[4]` was read as the function
  pointer `int (*)()`, and the declaration ended at the `[`. A parenthesized declarator
  followed by `[` is now a pointer to an array: `int (*)[4]`, `int (*)[3][4]` and the
  parameter in `void f(int (*p)[4])` keep their dimensions, base type and stars, so hovers
  show the real declaration and `(*rows)[i].field` offers the members. A function pointer
  returning a pointer now reads `char *(*)(int)` instead of `char * (*)(int)`.
- Completion documentation (M13.2 follow-up): libc descriptions and the "Requires
  #include <h>." note reached the suggest widget as raw Markdown, unlike signature help and
  hover. The completion engine now escapes both with `markdownText`. This is a guard, not a
  visible fix: Monaco already escapes raw HTML (`<strings.h>` rendered literally with and
  without the change, checked in Chromium), and no current description holds paired
  emphasis markers, links or backticks. A future description with Markdown syntax now
  renders literally too.
- libc catalog expansion (M13.2 follow-up): 158 → 447 symbols (194 functions, 177
  constants, 43 types, 33 macros) over 16 headers. That is the practical ISO C99/C11
  content of the 15 standard headers TraceLab lists, `<stdarg.h>` new among them. Also new:
  POSIX `<strings.h>` (`strcasecmp`, `strncasecmp`, `ffs`, also offered after
  `#include <`), and the POSIX extensions `strdup`, `strndup`, `strnlen`, `strtok_r`,
  `getline`, `getdelim`, `dprintf` and `asprintf`. Every `<stdint.h>` name also lists
  `<inttypes.h>`, so `#include <inttypes.h>` ranks `uint32_t` in tier 3. Left out: names
  with a leading underscore (so also `_Exit` and `_IOFBF` / `_IOLBF` / `_IONBF`), `gets`,
  `tmpnam`, `system`, the `f` / `l` math variants, and wide and multibyte characters. The
  entries moved into five data modules by header group, so `libcCatalog.ts` went from 245
  to 47 lines. Prototypes were checked against the headers by compiling: one translation
  unit per header includes only that header, takes the address of each function before
  redeclaring it with the catalog prototype (gcc rejects any incompatible type), and
  `sizeof`s each constant. All 16 units pass under `-std=gnu17` and `-std=gnu23` with gcc
  16.2.1 / glibc 2.44, and under `-std=gnu17` (TraceLab's effective default there) in the
  `tracelab` image (gcc 13.3, glibc 2.39). Under strict `-std=c17` only the names marked
  POSIX or GNU are rejected. Three injected mistakes (a wrong return type, a wrong header,
  a wrong parameter type) were each caught. Descriptions follow the local `man 3` pages.
- Function pointer parameter lists (M13.2 follow-up): the new round-trip test (every
  prototype must format back unchanged) found `void (*func)(void)` printed as
  `void (*func)()`, which declares unspecified parameters before C23. The declarator
  parser now keeps an explicit `(void)`, so `atexit` and user declarations like
  `void (*cb)(void)` show it. `int (*f)()` stays as written.
- Bundle (catalog follow-up), against the M13.2 escaping fix: `index-*.js` 472,753 →
  490,498 B (+17,745 B, +3.8 %; gzip 148.67 → 153.56 kB); `monaco-*.js` unchanged. No
  dependency was added.
- Verified (catalog follow-up): `make fe-lint fe-type fe-test` (650 Vitest tests in 63
  files) and `make fe-build`. In Chromium (`playwright-core` against `make dev`, 1440×900),
  12 checks passed with no console error or warning: literal `<strings.h>`, `*timer` and
  `[0, RAND_MAX]` in the suggest widget's details, `strings.h` and `stdarg.h` after
  `#include <`, and signature help for `atexit`, `getline`, `va_start` and `strtoull`.
- libc catalog (M13.2): first shipped with 158 ISO C symbols over 14 headers, grown to 447
  over 16 by the follow-up above. Each entry has a prototype (`restrict` omitted) and a
  one-line description; `errno`, `stdin`, `stdout`
  and `stderr` are prototype-less macros. A user symbol of the same name hides the libc
  entry in completions, signature help and hover.
- Hover behaviour change (M13.2): `useValueHover` keeps one provider and returns
  `pickHover(runtime, () => staticHoverAt(…))`, so a runtime value always wins and the
  static index is never consulted while one exists. A variable with no runtime value now
  shows its static declaration instead of nothing: hovering `a` in `swap` while stopped in
  `partition` shows `int *a` and "parameter of swap()", never a value. The M13 hover
  check was updated to expect that.
- Indexing time (M13.2): in Chromium on `make dev`, the median of 50 runs of
  `indexSource` over `avl_rotations.c` (94 lines) after one warm-up was 0.30 ms
  (min 0, max 1.1 ms, at the browser's timer resolution), under the 1 ms budget. Requests
  reuse the memoized index while the buffer is unchanged.
- Browser verification (M13.2) ran Playwright directly again (`playwright-core` 1.65.2
  with the installed Chromium, headless, 1440×900) against the running `make dev`,
  because the MCP server's `chrome` channel is still missing. 52 checks over member
  completion, signature help, directives and headers, suppression and ranking, hovers,
  `Escape` and the read-only switch, the M13 regression (gutter breakpoints, heat, inline
  values, hover values, bit inspector) and indexing time all passed, with no console error
  or warning. Each section ran in a fresh browser context instead of restoring the buffer
  with `Ctrl+Z` (undoing past the edits also undid the preset load), and carets were placed
  with `Ctrl+Home` and arrow keys rather than clicks.
- Bundle (M13.2), against M13: `monaco-*.js` 3,399,599 → 3,529,580 B (+129,981 B; gzip
  865.36 → 899.52 kB) for the three contributions; `index-*.js` 429,331 → 472,594 B
  (+43,263 B, +10.1 %; gzip 134.77 → 148.60 kB) for the engine and the libc catalog;
  `monaco-*.css` 152,111 → 167,592 B (+15,481 B); `index-*.css` +36 B. No dependency was
  added.
- Verified (M13.2): `make ci` (ruff, `mypy --strict` over 100 files, 488 backend tests at
  90% coverage; ESLint, `tsc`, 635 Vitest tests in 61 files, Vite build, no contract
  drift, wire schema still v4) and the Playwright checklist above. `Makefile`, `ci.yml` and
  `docker/` need no change: Vitest finds the new test files itself and no tool was added.
  `docs/security.md` reviewed, unchanged: no native tool, sandbox or container change. The
  container gate does not apply.
- Final state (M13.2, after the review fixes): 447 libc symbols over 16 headers.
  `index-*.js` is 490,498 B (gzip 153.56 kB), +61,167 B (+14.2 %) against M13's 429,331 B
  (gzip 134.77 kB); `monaco-*.js` stays 3,529,580 B. 650 Vitest tests in 63 files and 488
  backend tests pass. The post-review fixes, each with unit tests, kept signature help open
  in literals, skipped it in declarations and made it prefer definitions; rendered macro
  bodies as C code blocks; parsed pointer-to-array declarators (`int (*p)[4]`) and kept
  `(void)` in function pointer declarators (`void (*)(void)`); escaped completion
  Markdown; and added unit tests for hover precedence (a runtime value over the static
  declaration) and for closing the suggest widget and parameter hints when the editor
  turns read-only.
- Showcase preset (M13.5): `showcase_demo.c` (178 lines, 163 non-blank) is a route
  planner: a heap adjacency-list graph (`make_graph`, `add_edge`), a BFS over a linked
  queue whose nodes `dequeue()` frees, a Bellman-Ford DP table `dp[ROUNDS][V]`, a
  recursive `print_route`, then `free_graph()`. It shows multi-field struct cards with
  pointer badges, `[FREED]` queue nodes (a dangling local after `free()`, never a
  warning), 1D arrays reached from a caller frame, a 2D matrix with `[row][col]` access,
  a call depth of 5, a bitmask (`seen` = 0x1f), a `double` (`mean_hops` = 1.4) and a
  `float` showing float32 rounding (`mean_weight` = 3.8333…), and dimmed guards not taken
  on its input (both `return NULL` paths of `make_graph`, the `out of memory` exit, the
  `unreachable` branch). Traced in `into` mode: 453 steps, no memory warning, exit 0,
  stdout `route: 0 -> 2 -> 3 -> 4 (3 edges, cost 12)`; Memcheck clean with 14 allocations
  and 14 frees. `backend/tests/integration/test_showcase.py` proves all of that on the
  real toolchain (and in the hardened container through `make docker-test`), and a Vitest
  test keeps the backend fixture byte-identical to the preset.
- Recording generator (M13.5): `make demo-recordings` re-traces every preset with
  `TraceEngine` and writes format-v1 recordings whose frames are the events' wire JSON.
  The first determinism check failed: 5 of 12 files differed between two shells. GDB
  passes its environment to the program and, with ASLR off, the environment's size moves
  the stack, so a different `OLDPWD` or session variable shifted every stack address. The
  script now traces under `{PATH, LC_ALL=C}` only, and two runs from shells with different
  `OLDPWD` and a 300-byte extra variable produce identical bytes. Addresses still depend on
  the machine (glibc, kernel, `PATH`), so a regeneration elsewhere shows address churn in
  an otherwise unchanged preset. Recordings measured on this machine:

  | Preset | Steps | Raw KiB | Gzip KiB |
  | --- | ---: | ---: | ---: |
  | showcase-demo | 453 | 3,590.3 | 40.6 |
  | avl-rotations | 566 | 1,929.5 | 21.7 |
  | dijkstra | 197 | 1,394.5 | 15.8 |
  | dsu-parent-array | 111 | 1,032.1 | 11.0 |
  | dsu-node-table | 121 | 788.4 | 8.8 |
  | quicksort | 181 | 197.1 | 4.1 |
  | matrix-min-path | 181 | 189.7 | 4.4 |
  | circular-list | 59 | 98.6 | 2.2 |
  | doubly-list | 49 | 81.3 | 2.2 |
  | pointer-matrix | 52 | 35.3 | 1.7 |
  | binary-search | 44 | 30.5 | 1.4 |
  | leak-and-uaf | 24 | 17.2 | 1.4 |
  | **12 files** | **2,038** | **9,384.3** | **115.2** |

  The Vitest budget is 6 MiB per file, 16 MiB raw and 384 KiB gzip in total. The files
  are marked `-diff linguist-generated` in `.gitattributes`. The pre-merge review found
  that `SOURCE_DATE_EPOCH`, the last commit touching the presets, moves with every preset
  commit: after the usual edit, regenerate, commit cycle, the next run restamped all 12
  recordings. The generator now keeps a file that equals the new recording apart from
  `created_at`, along with its stamp. A run with the epoch moved to 2033 leaves all 12
  committed recordings byte-identical.
- Demo loader and guards (M13.5): the static demo goes through `importRecording` and
  `traceStore.load` unchanged; a newer pick aborts the older download and a late result is
  dropped. Beyond the planned guards (Run and `Ctrl+Enter` through `runCurrentProgram`,
  *Edit source*, stdin, trace granularity, the audit tab), the failure banner's *Retry* is
  hidden in the demo: an imported recording that ended on a connection error would
  otherwise call `traceStore.rerun` and open a trace socket. After a failed download the
  Run slot offers *Load replay*, because re-picking the selected example in the dropdown
  does nothing.
- Active line at boot (M13.5): the browser pass found the showcase's first line (126)
  just below the editor viewport on load. The demo loads its trace before Monaco mounts,
  so the one reveal ran against a provisional layout. `CodeEditor` now reveals the active
  line again when the editor is laid out again. The final review caught the first version
  doing that on every layout, in normal mode too: a user who had scrolled away from the
  paused line was pulled back by any splitter drag, window resize or I/O drawer toggle. It
  now follows the active line across layouts only until the user takes the view (wheel,
  pointer, key or touch input in the editor, or a click-to-jump), and again from the next
  stop. Comparing scroll positions does not work: Monaco moves the scroll position itself
  during a layout (seen in jsdom as 0 → 3 before the handler ran).
- Skip-layer edges (M13.5): in the showcase at step 88 the logical graph is ranked
  `0 → 2 → 1 → 3 → 4`, one vertex per rank, so the Auto (layered) layout stacks it on one
  vertical line. The skip edges `0 → 1` and `2 → 3` ran straight through vertices 2 and
  1, and their labels piled up on the column. `edgeBends.ts` now bends each skip edge
  around the skipped ranks (an `unbundled-bezier` with a computed control-point distance,
  sides alternating on the column), and labelled layered layouts get 40 px more between
  ranks. The active edge's label (`weight: 3 (weight = 3)`, about 140 px) still ran under
  vertex 3 and the `e→` badge when drawn along the edge, so it now stays upright. The
  bends are keyed by direction plus ordinal rather than by edge id: ids include the
  label, so a label change on a non-structural step would otherwise drop the arc. Trees,
  lanes, rings and Organic draw edges straight as before; switching to Organic or
  Circular and back restores the arcs.
- Pages workflow (M13.5): `pages.yml` builds on pushes to `main` that touch `frontend/`,
  the `Makefile` or the workflow, and on `workflow_dispatch`. Action majors were checked
  against each repository's latest release on 2026-12-06 (`checkout@v7`,
  `setup-node@v7`, `configure-pages@v6`, `upload-pages-artifact@v5`, `deploy-pages@v5`)
  and their `path`, `base_path` and `page_url` names against each `action.yml`.
  `actionlint` 1.7.12 (the `rhysd/actionlint` image) reports no error in either workflow.
  `ci.yml` keeps `checkout@v4` and `setup-node@v4` for now. One-time setup per repository
  or fork: *Settings → Pages → Source: GitHub Actions*.
- Browser verification (M13.5), `playwright-core` 1.65.2 with the installed Chromium
  (headless, 1440×900, a fresh context per section). Demo bundle on `vite preview --mode
  demo` (`:4173/TraceLab/`): 43 checks passed on two consecutive runs. They cover boot
  (`Replay · 453 steps`, the active line in view, the badge linking `#quickstart`); the
  graph in `bfs` (8 physical nodes, a 5-vertex logical graph, an Organic override kept
  across a step, the node inspector); the `dp` matrix with `dp[0][v] -> dp[0][0]`, the 1D
  arrays and the `main` caller frame; the bit inspector on `seen`, `mean_hops` and
  `mean_weight`; heat, unreached blocks, inline values, a hover value and a static hover;
  `F9` in `dequeue`, `F5`, `Shift+F5` and `Ctrl+F10`; Export
  (`tracelab-showcase-demo-*.tracelab.json`) and re-Import; the use-after-free banner and
  the AVL tree layout; the disabled Run, *Edit source*, stdin and audit states; and a
  routed 404 on one recording (amber `HTTP 404` banner, *Load replay* recovers). A
  separate 6-check pass covers the active-line follow on a real layout: after scrolling to
  line 1 with the wheel, a window resize leaves the view on line 1 (a bundle built without
  the follow fix snapped back to line 113); seeking to a new stop reveals it again, and a
  resize then keeps it in view. Over the
  whole session: no console or page error, no response of 400 or more (apart from the
  deliberate 404), no `/ws/` or `/api/` request and no WebSocket. Normal mode, on a
  `make dev` started for the check and stopped afterwards: 11 checks passed. Quicksort is
  still the default, the showcase is listed first and runs live to `Finished · 453 steps`,
  the graph, matrix and caller frames render, and its Memory audit is clean (14 of 14
  allocations freed), with no console error.
- Bundle (M13.5), against M13.2's final 490,498 B: the normal `index-*.js` is 500,724 B
  (+10,226 B; 154,658 B with `gzip -9`), about half of it the showcase source and the rest the demo
  modules, which stay in the normal bundle behind the runtime flag. `monaco-*.js` is
  unchanged at 3,529,580 B. `dist/` is 5.21 MB (5,206,718 B) and carries no recordings;
  `dist-demo/` is 14.82 MB, of which 9.61 MB are the recordings (about 115 KiB over the
  wire with gzip). No dependency was added; `package-lock.json` and `uv.lock` are
  unchanged.
- Verified (M13.5): `make ci` (ruff, `mypy --strict`, 516 backend tests at 91% coverage;
  ESLint, `tsc`, 695 Vitest tests in 77 files, the normal and demo Vite builds, no contract
  drift, wire schema still v4); `make docker-test` (446 unit tests in the image build, 64
  integration tests in the hardened sandbox, including the showcase);
  `DOCKER_CONTEXT=default make docker-smoke TRACELAB_PORT=18080` (UI, traces, audit,
  hardening, no leftover processes); the runtime image has no `/app/static/recordings`;
  and the Playwright checks above.
- Live leak detection (M14). The design was fixed up front as thirteen binding decisions:
  allocations stay syntactic (D1: a block is *tracked* only when `lvalue = malloc /
  calloc / realloc(size)` with a side-effect-free size was seen; the exact allocator
  journal is M15, and glibc chunk-header usable sizes are never used); a sticky
  exactness gate (D2); five evidence tiers, cheapest first, with raw reads only on
  candidate steps under a 256 KiB budget (D3); interior pointers keep blocks alive (D4);
  three verdict gates (D5); attribution to the caller's call line after a return (D6);
  `definite` / `indirect` kinds with cycle promotion (D7); terminal `LEAKED` blocks drawn
  from the ledger (D8); tracked-bytes accounting with realloc as free plus alloc (D9);
  a Memcheck-style exit report (D10); v4 recordings upgraded on import (D11); the
  Valgrind aux stacks and Callgrind reader (D12); and an orange leak tone everywhere (D13).
  [architecture.md §3.10](architecture.md#310-live-leak-detection) describes the result.
- Open questions (M14), answered on 2026-12-08: untracked allocations
  (`malloc(strlen(s) + 1)`, `return malloc(...)`, `strdup`, allocations passed as
  arguments) stay drawn but unjudged until M15, rather than calling `strlen` in the
  inferior; `over` mode turns leak checks off for the rest of the trace at the first
  stepped-over user call, with heap accounting kept; leaked cards stay to the end of the
  trace, capped at the 8 newest; v4 recordings are upgraded on import (they load with
  "Heap not recorded") instead of being refused; and a loss caused by a return is
  reported on the caller's call-site line (`make_node(4);`), not on the callee's `}`.
- No false positives (M14). Every place where a word nobody read could hold the last
  reference makes the step `inconclusive` instead of reporting a leak. Reviews of the
  detector turned up and closed these holes, each with a regression test: an untracked
  heap table held directly by a local, or by a global, and allocated big enough
  (≥ 128 KiB) to be `mmap`ed outside the brk heap (`untracked_tables.c`); a stack pointer
  array beyond the element cap; a struct field typed `void *` or with a typedef'd or
  unresolvable pointer type; a type whose `ptype` failed (treated as possibly hiding a
  pointer, `UNKNOWN_NESTING`); and a value in flight through `return f(x);`, which lives
  only in the return register (now a root via `Stepper.transit`). A first version
  bounded the brk heap with `&__curbrk`; GDB resolves that symbol to the dynamic loader's
  stale private copy in this image, so the bound is the inferior's `RLIMIT_AS` above
  `&_end` instead (with randomization off, the brk heap cannot grow beyond it), plus the
  shared-library / `mmap` window. Words in the unmappable gap between them, such as text
  read as a word, are never suspects; that keeps `leak_patterns.c`'s char-buffer leak
  `complete`.
- Missed frees (M14, final review). The other half of the no-false-positive rule is that
  no `free` may happen out of sight while the ledger claims to be exact. The final review
  reproduced six programs whose frees the first gates missed, each reported as a
  `definite` leak: `for (...) free(bufs[i]);` on one line (one GDB `next` runs every
  iteration, while the arguments were evaluated once), `while (p) { free(p); ... }`,
  `reallocarray`, `getline(&line, &cap, f)` growing a tracked buffer,
  `tdestroy(root, release)` with a freeing callback, and a `pthread_create` worker that
  frees its argument. `inspect/exactness_gate.py` now turns the ledger inexact on allocator
  calls in a one-line loop, on any uncaptured `realloc` / `reallocarray`, on a freeing
  callback (computed transitively over the user functions' bodies, so read-only `qsort`
  comparators stay exact), `free` or a function pointer handed to library code, and on
  `&p` of a non-scalar handed to a library call outside a never-releases list. As a
  backstop, an allocator returning an address the ledger holds as live proves a missed
  free and turns the ledger inexact too. The six programs are integration fixtures
  (`untraced_*.c`), and each one failed on the code before the fix. In the same pass,
  `TypeResolver` stopped swallowing `TraceAbort` during `ptype`, a failed resolve with a
  pending `realloc` turns the ledger inexact, and the brk-zone bound uses the program's
  real `RLIMIT_AS` (the debugger's when `prlimit` is missing).
- Stepping returns in `into` mode (M14). GDB finishes a line in the stepping mode of the
  frame that started the command, so after a callee returned mid-line, a plain step
  stepped *over* the caller's remaining calls: `use(make())` never entered `use`, and a
  returned pointer passed straight into another call looked lost for a step (24 false
  positives on the AVL trace before the fix). The stepper now finishes the frame from its
  closing brace and re-steps the caller's line, keeping the returned value as a root
  while it is in flight. A one-line function holding a user call (`{ return make(x); }`)
  had the same hole one level up and produced a real false leak (`one_line_helpers.c`);
  such frames are finished too, and if the line could run a second user call the ledger
  turns inexact (`one_line_repeat.c`). The extra stops are visible: the AVL trace records
  2,490 stops instead of 1,948.
- AVL timing (M14), five runs each on the same machine with `TraceEngine` directly:
  `main` 1,948 stops in 3.96 s median (2.03 ms per stop); M14 2,490 stops in 5.88 s
  (2.36 ms per stop). The per-stop cost rose about 16 % (heap counters and the leak pass
  on every stop, all from evidence already read; the trace sends no memory read and every
  step is `complete`), and the stop count rose 28 % from the stepper change. Both stay far
  under the 20 s budget (25 s on CI).
- Valgrind (M14). Real xtree reports from Valgrind 3.25.1 hide Memcheck's replaced
  allocators: `p = malloc(n)` is a *self* cost of the user line, with no `calls=` record
  into `malloc`, so the reducer keeps both user→non-user calls and nonzero self costs on
  user lines, naming the allocator calls written on that line. Sites sort by total bytes;
  in `memcheck_categories.c` the 4,096-byte `printf` stream buffer charged to line 38
  comes first. A Memcheck record cut off mid-write is dropped whole (the existing
  invariant), so a timeout never shows a half-written stack. `make audit-fixtures`
  re-records the frontend audit fixtures from real runs.
- Frontend (M14). The heap strip colours were checked with the dataviz validator against
  the panel surface `#0b1220`: emerald-500 `#10b981` (live) and orange-600 `#ea580c`
  (leaked) pass every check, while the 400 shades fail the dark lightness band; leak
  ticks use orange-400 as thin marks. Hazard tones exclude `leak`
  (`HazardTone = Exclude<SafetyTone, "leak">`), since a local hazard is never a leak. A
  program with no heap allocation now reads "The program made no heap allocations." in
  the audit verdict instead of "All 0 allocations were freed.".
- Bundle (M14), against M13.5's 500,724 B: the normal `index-*.js` is 514,854 B
  (+14,130 B, +2.8 %; 159,058 B with `gzip -9`) for the leak UX, the heap strip and
  readout, the audit components and the heat toggle. `monaco-*.js` is unchanged at
  3,529,580 B. `dist/` is 5.22 MB; `dist-demo/` is 17.03 MB, of which 11.81 MB are the
  recordings. No dependency was added; `package-lock.json` and `uv.lock` are unchanged.
- Recordings (M14): regenerated for wire schema v5 with `make demo-recordings`; 11.81 MB
  raw (9.61 MB before, mostly from the extra stops and the `heap` object on every frame),
  141 KB with `gzip -9`, inside the 16 MiB / 384 KiB budget. `recordings.test.ts` now
  checks the raw files' `schema_version`, since `parseRecording` upgrades v4 frames and
  the parsed version alone cannot tell a stale recording.
- Known limits (M14): only tracked blocks are counted and judged (see the open questions
  above). Every exactness gate turns leak checks off (`untracked`) for the rest of the
  trace, conservatively: `scanf("%d", &global_n)` does too, because a global's type is not
  in the frame. A struct value in flight or an undecoded container makes a step
  `inconclusive`. `exit()`, a crash or a timeout gives no exit report. Reachability cannot
  follow encoded pointers (an XOR-linked list, a pointer kept as an offset outside its
  block), which Memcheck reports as lost as well, nor pointers held only by `__thread`
  variables. Read-only callbacks run from libc (a `qsort`
  comparator) leave no stops. Peak bytes are measured at stop granularity.
- Editor corner (M14): the browser pass found the *Heat: Steps | Allocations* toggle
  hidden under the *Replay* / *Edit source* chips whenever a trace was loaded (both were
  positioned at the editor's top-right corner on their own). `EditorCorner` lays them out
  in one row; its test fails on the old layout.
- Browser verification (M14), `playwright-core` 1.65.2 with the installed Chromium
  (headless, 1440×900, a fresh context per section), two consecutive runs on each target.
  `make dev` (`:5173`): 23 checks passed. They cover the live `leak-and-uaf` trace
  (`Finished · 24 steps`); the orange banner and gutter marker on `kept = NULL;` (line 23)
  at step 12; the heap strip, its leak tick and a readout matching the recorded
  `HeapStats` (`Heap 16 B in 1 block · peak 32 B · leaked 16 B`), and the exit split on
  the last step; the `[LEAKED]` card in Pointers & Graph and its inspector, whose
  allocation (line 11) and loss (line 23) lines flash their lines when clicked; the Memory
  audit with two aux stacks whose frames jump to their lines, a four-row allocation sites
  table whose rows jump, and the *Allocations* heat (disabled with its hint before the
  audit, drawn after it); and a v4 recording exported from `main` importing with "Heap
  not recorded". Static demo (`:4173/TraceLab/`): 17 checks passed. They cover the same
  leak, heap and inspector checks on the replay, the *Allocations* button disabled with
  the demo reason, the audit tab without a backend action, and the v4 import. No console
  or page error and no response of 400 or more on either target.
- Verified (M14): `make ci` (ruff, `mypy --strict`, 940 backend tests at 93 % coverage;
  ESLint, `tsc`, 749 Vitest tests in 82 files, the normal and demo Vite builds, no contract
  drift, wire schema v5); `make docker-test` (851 unit tests in the image build, 89
  integration tests in the hardened sandbox); `DOCKER_CONTEXT=default make docker-smoke
  TRACELAB_PORT=18080` (UI, AVL trace of 2,490 steps, deterministic addresses, a live leak
  with 16 B lost at exit, an audit with aux stacks and 4 allocation sites, hardening, no
  leftover processes); `make fe-build-demo` under `/TraceLab/`; regenerated demo
  recordings identical after the final-review fixes; and the browser checks above.
- Exact allocation tracking (M15). The design was fixed up front as five decisions. D1:
  capture through a link-time `-Wl,--wrap` shim rather than `LD_PRELOAD` (which sees
  libc's own allocations and needs caller classification) or silent GDB breakpoints
  (two ptrace stops and MI round trips per call); the linker redirects only the user's
  object file, so the user/libc split is free and exact. D2: journal ABI v1, a 64-byte
  header plus 40-byte records in a `MAP_SHARED` file the backend presizes (the program
  never grows it), one process-wide spinlock for causal order across threads, `free`
  recorded before the real call, a commit word stored last so a thread halted mid-write
  is read at the next stop, and `lost` bits for overflow, re-entrant calls and
  allocations before attach (a fourth bit, for forked children, is reserved and never
  set: the child detaches instead). D3: `HeapLedger.exact` now means "journal attached,
  nothing lost"; reachability uncertainty is separate and sticky (`roots_hidden_reason`,
  `inconclusive`), and blocks a library may retain are pinned. D4: site lines from the
  wrapper's return address and one lazy `-symbol-list-lines` per session (line 0 when
  libc ran the call). D5: wire schema stays v5; no contract changed.
- Open questions (M15), answered on 2026-12-10: M15 is the journal alone on v5, and the
  In-GDB Python extension and recording windows move to M15.5 (Callgrind stays M16); no
  `AllocationSite.via` field (it would need v6); a sticky `inconclusive` from
  `pthread_create` on, rather than inspecting every thread's frames; dev builds the shim
  lazily under `<workspace_root>/.alloc-shim/` while the image ships a read-only
  prebuilt object per architecture; the implementation plan stays local.
- Ownership-transfer sizes (M15) are exact by contract, never read from glibc chunk
  headers: `strlen(result) + 1` for `strdup` / `strndup` / `realpath`, the return value
  + 1 for `asprintf` / `vasprintf`, the new `*n` for `getline` / `getdelim`. A changed
  `*lineptr` is a realloc (one free plus one allocation, as Memcheck counts it). These
  wrappers do not hold the journal lock across the real call (blocking input under a
  spinlock could deadlock); a reorder only trips the live-address backstop. A program
  that defines `malloc` / `free` itself is compiled plain (`untracked`); one that defines
  `strdup` or `getline` only drops that wrap. gcc folds `realloc(NULL, n)` into
  `malloc(n)` even at `-O0`.
- No false positives (M15). Tracking `strdup` blocks for the first time made pinning
  mandatory: `putenv(s)`, `setvbuf(f, buf, …)` and `tsearch(key, …)` keep the only
  reference in libc memory. Two reviews reproduced and closed, each with a fixture that
  failed before its fix: a wrapper call in flight at a stop (the ledger is `lagging`, that
  stop `inconclusive`); an allocation before the shim attached; `s = strdup(t);
  putenv(s);` on one line and one-line loops handing values they set; a block returned by
  a function whose `return` spans lines, held only by the return register on the closing
  brace; values returned mid-line into a pending call (`both(make(a), make(b))`); stale
  sizes after journal loss (`proven_size` is `None` while inexact); `argz_*` / `envz_*`
  reallocating a block by address; one-line loop indices judged before the line set them;
  and over-mode helpers that pass only scalars, which no longer hide roots. The shim
  stores its own mapping pointer bit-inverted, since a plain pointer in the program's
  `.bss` made every leak check `inconclusive` (an unreadable container reached from the
  globals). A determinism check found the shim's constructor leaving a `struct stat`
  on the stack, so programs reading uninitialised locals printed different values on
  every run; it now sizes the journal with `lseek` (`journal_uninitialised.c`).
- Threads (M15). A thread spawn is detected both syntactically (`pthread_create`,
  `thrd_create` on the stepped line) and from GDB's `=thread-created`, which catches
  spawns inside stepped-over helpers or libraries at no MI cost. Accounting stays exact;
  leak checks stay `inconclusive` from that line on.
- AVL timing (M15), median of five local runs without coverage: 2,490 stops in 5.92 s
  (M14: 5.88 s), 5,628 `evaluate_many` batches (5,676 before M15, since the per-line
  size and `free()` argument evaluations are gone). The journal adds no MI command per
  stop.
- Known limits (M15): ownership-transfer calls the shim does not wrap (`scandir`,
  `open_memstream`, `getcwd(NULL, 0)`, …) leave their blocks untracked (drawn, never
  judged), and their later `free()` changes no tracked state. Threads and thread-local
  variables give `inconclusive`. A struct passed by value to a retaining API
  (`hsearch(e, ENTER)`) is pinned only through its first pointer word. Encoded pointers
  are not followed. `exit()`, a crash or a timeout gives no exit report. Heap counters
  keep counting after the journal is lost, but `untracked` already marks them unproven.
  On arm64, return addresses are masked to 48 bits before the line lookup (pointer
  authentication); the arm64 image is proven by the CI leg only (QEMU cannot `ptrace`).
- Bundle and recordings (M15): the normal `index-*.js` is 515,227 B (+373 B against M14,
  the unknown-line wording); `monaco-*.js` is unchanged. `dist/` is 5.22 MB and
  `dist-demo/` 17.03 MB. The recordings were regenerated with the shim (heap addresses
  shift deterministically by the shim's `.text` and `.bss`): 11.81 MB raw, 141 KB with
  `gzip -9`, inside the 16 MiB / 384 KiB budget, identical across two runs. No dependency
  was added; `package-lock.json` and `uv.lock` are unchanged.
- Browser verification (M15), `playwright-core` with the installed Chromium (headless,
  1440×900, a fresh context per section). `make dev` (`:5173`): `leak-and-uaf` stepped
  with *Step over* and scrubbed over all 24 steps shows the use-after-free on line 19 at
  step 9, the leak of `kept` (16 B allocated at line 11) on line 23 at step 12, the heap
  strip with one leak tick, and "0 B still reachable · 0 B possibly lost · 16 B lost" at
  exit; a custom program with `strdup("hello")` and `strdup("tracelab!")` shows exactly
  6 B, then 16 B in 2 blocks, back to 0 B after both frees, with no leak and nothing lost
  at exit. Static demo (`:4173/TraceLab/`): the same `leak-and-uaf` readouts on the
  replay. No console or page error and no response of 400 or more on either target.
- Journal reader hardening (M15, final review). The traced program can open its own
  journal (the path is in its environment), and the first reader mapped it lazily by
  path: a program that truncated the file killed the whole server with SIGBUS at the next
  stop, and one that left a FIFO at the path from a constructor blocked the trace forever,
  holding a session slot and never reaping GDB. The reader now opens the file once before
  the program runs (`O_NOFOLLOW | O_NONBLOCK`, regular files only), keeps the descriptor
  and reads it with bounded `pread`; a short read marks the journal lost.
  `journal_truncated.c` (the program then faults on its own write, which ends only its
  trace) and `journal_swapped_for_fifo.c` failed before the fix, as did three unit tests.
- Arm64 CI (M15). The first PR run failed only on the arm64 leg, which cannot run
  locally. arm64 gcc evaluates call arguments left to right, so
  `both(strdup("x"), make("third"))` ran `strdup` and then stepped into `make` while
  the block sat in `main`'s temporaries only: a false leak that amd64's right-to-left
  order hid. Blocks replayed at a stop deeper than the deepest frame it shares with the
  previous stop were allocated on that frame's unfinished line, and now stay roots until
  a stop returns there (`journal_library_arg_before_call.c` covers both argument orders
  and still reports a dropped `strdup`; it failed on amd64 before the fix). The same run
  showed that arm64 glibc's `crt1.o` defines a local `__wrap_main`, so the
  uninstrumented-binary check now looks only for the shim's own wrappers.
- Container UID (M15). After that fix, the arm64 leg failed every thread test: workers
  never ran (their frees were missing) and the shim thread fixture crashed in
  `pthread_join`: `pthread_create` was failing (run as uid 1000, the hardened fixture
  exits with its create-failed code). `RLIMIT_NPROC` is "tasks
  this UID owns + 64", counted through `/proc`, which inside the container lists only the
  container's tasks; the kernel counts the UID's tasks on the whole host, and GitHub's
  `runner` user is uid 1001, the image's UID until then. Running the test image locally
  as uid 1000 (about 1,400 host threads) reproduced the five failures, and uid 10001
  passed them. The image now runs as uid/gid 10001 (Dockerfile, the compose tmpfs owner,
  the smoke check, the docs), and the shim thread fixtures return 2 when
  `pthread_create` fails instead of joining an unset thread. The bug predates M15; its
  thread fixtures are the first to spawn enough threads to hit it.
- Verified (M15): `make ci` (ruff, `mypy --strict`, 1,049 backend tests at 94 % coverage;
  ESLint, `tsc`, 750 Vitest tests in 82 files, the normal and demo Vite builds, no contract
  drift, wire schema v5); `make docker-test` (908 unit tests in the image build, 129
  integration tests in the hardened sandbox; the preset regression is skipped there
  because the frontend presets are not in the image, and runs natively);
  `DOCKER_CONTEXT=default make docker-smoke TRACELAB_PORT=18080` (UI, AVL trace of 2,490
  steps, deterministic addresses, a live leak with 16 B lost at exit, the journal
  tracking a `strdup` block held by libc, an audit with 4 allocation sites, the prebuilt
  shim, hardening, no leftover processes); and the browser checks above. Every gate was
  rerun after the final-review and arm64 fixes. The docker-test
  gate caught two lazy-shim unit tests that read the image's `TRACELAB_ALLOC_SHIM_OBJECT`;
  they now pass `alloc_shim_object=None` explicitly.
- Decisions (M15.5). D1: the extension answers on the existing MI channel as
  `^done,json="…"`, unescaped by the transport in one pass; no side pipe, so the inferior
  inherits no extra descriptor. D2: the extension reads (`-tracelab-hello`,
  `-tracelab-frames`, `-tracelab-crawl`, `-tracelab-journal-arm`,
  `-tracelab-journal-spill`) and writes only the spilled journal laps and header words;
  every verdict stays in the backend. D3: stepping stays in
  the backend, since moving `-exec-step` into Python changes how `*stopped` is reported.
  D4: the extension is required (GDB ≥ 13 with Python, checked by both images and
  `make dev-check`); the legacy MI read paths were deleted once the parity gate passed.
  D5: `--nx`, `set auto-load off` before the target loads, the script sourced by absolute
  path from the installed package, every command bounded by nodes, bytes and frames.
  D6: journal ABI v2 spills a full lap through a breakpoint whose `stop()` returns
  `False`, zeroing the commit words and `reserved`; the backend parses the laps with the
  same validating reader, and past `alloc_journal_spill_max_records` the shim's sticky
  `LOST_OVERFLOW` bit is set. D7: a bound is `{line, hit}` counted in GDB breakpoint hits
  (a loop header is hit once, on entry); before the window the program runs natively
  under the session clock only, and records replayed at the opening stop get step 0
  ("before the first recorded stop"). D8: no false positive across the window: every
  block alive at the opening is a provisional root while main's caller chain is
  suspended, a sentinel hit on any retention line gives sticky `inconclusive`, and a
  pre-window block lost with no in-window proof is counted as lost before the window
  (`LeakSite(step=0, line=0)`, no line warning).
- Open questions (M15.5), answered on 2026-12-12: `union` / bitfields, `*(p + i)`
  accesses and the unified byte view move to M15.6 (wire schema v7, since the byte view
  adds an event). The other five shipped as recommended: retention before the window is
  all-or-nothing (`inconclusive`), the ABI v2 spill is kept, bounds count breakpoint hits
  and the UI says *hit*, the peak before the window is measured at stop granularity, and
  fresher caller values read live are a fix (`caller_written_through_alias.c`), not a
  parity break.
- Performance (M15.5). The first extension crawl was slower than MI (AVL 8.31 s against
  5.77 s): per-field `Value.__getitem__` and `format_string` inside GDB's Python, not the
  channel. Each crawl now reads one block with one `read_memory`, decodes plain integers
  and pointers with `struct` from a cached per-type layout, and still formats every other
  member (char arrays, enums, bools, floats, bitfields, function pointers, nested
  aggregates) with GDB, so values print exactly as before. On AVL (median of five, no
  coverage) `-data-evaluate-expression` fell from 40,627 to 2,841 and
  `-stack-list-frames` from 3,196 to 706; the trace takes 4.56 s against 5.55 s on the
  legacy paths. The plan's 4.2 s and ≤ 8,500-batch targets were missed (each extension
  call is one batch: 11,670); CI pins the MI counts at measured + 10 %, not wall time.
- Review fixes (M15.5). Three batch reviews: a `const`- or `volatile`-qualified link
  pointee made `lookup_type` fail and the graph grow one node per stop (fixed with
  `unqualified()`, `crawl_decoding.c`); the spill cap counted cumulative records rather
  than held ones; a window stopping inside a libc-called comparator built its exit report
  inside `qsort` (`window_stop_callback.c`): the tail now finishes until a stop lands in
  `main` with a stack depth of 1, because the image's libc, with inlined
  `msort_with_tmp`, leaves two frames per `finish`; provisional roots no longer hide
  in-window leaks after address reuse; and the stop bound is a never-stopping counter
  breakpoint, so `start.hit` and `stop.hit` count the same way. A browser pass found that
  clicking in the editor to move the caret closed the *Window* popover and reopening it
  discarded the unsaved start line; the draft now lives until *Apply*, *Clear* or a
  replaced window (`windowRevision`). The final review found the mirror image of the opening's
  gap: the native tail after a stop bound ran retention lines and thread spawns unseen,
  so a stop before `putenv(e); e = NULL;` called the `strdup` block lost at exit
  (`window_retained_after.c`, `window_retained_in_caller.c`, `window_thread_after.c`
  failed before the fix). The tail now arms the sentinels again, counts every line
  suspended on the stack at the stop as run, and hides roots for a thread; the exit
  report is then unknown, never a false "lost". A spill the extension rejects, or a lap
  counter that moves while the spill is not armed (the header is in program-writable
  memory), now marks the journal corrupt instead of aborting the trace. Not changed: a
  pre-window block held only by a provisional root and dropped once the stack returns to
  `main` still counts as lost before the window, because it cannot be told apart from a
  block already unreachable at the opening, and blaming the return line could be wrong.
- Known limits (M15.5): a stop line hit only inside stepped-over code ends the window at
  the next recorded stop on that line (over mode may record past the N-th hit); no node
  inspector wording for blocks allocated before the window (only the heap readout and
  the exit report name them); `source_lines` splits on `\f`, `\v` and U+2028 where gcc
  does not (pre-existing, would misnumber every line). A pre-existing flake,
  `test_uninitialised_stack_bytes_are_the_same_every_run`, fails in 10–20 % of hardened
  container runs on `main` too; it is left for a follow-up.
- Bundle and recordings (M15.5): the normal `index-*.js` is 523,980 B (+8,753 B against
  M15: the Window control, its model and the v5 → v6 upgrade); `monaco-*.js` is unchanged.
  `dist/` is 5.23 MB and `dist-demo/` 17.20 MB. The recordings, regenerated at v6, are
  11.97 MB raw and 142 KB with `gzip -9`, inside the 16 MiB / 384 KiB budget, identical
  across two runs and identical to `main`'s after the v5 → v6 upgrade. One dev
  dependency was added, `types-gdb` (type stubs for the extension under `mypy --strict`),
  with `uv.lock` in sync; `package-lock.json` is unchanged.
- Browser verification (M15.5), `playwright-core` with the installed Chromium (headless,
  1440×900, a fresh context per section). `make dev` (`:5173`): on the doubly linked
  list, *caret* filled the start line (13, hit 3), a click in the editor moved the caret
  to line 29 and closed the popover, reopening it kept the start, and *caret* filled the
  stop (29, hit 2); the run of 21 steps showed both hatched caps with their tooltips, and
  an export and re-import kept the steps, the window, the caps and the exit report. A loop
  that overwrites `p = malloc(32)` with its window at the 3rd hit showed "leaked 128 B ·
  32 B lost before the window" and the lead-in cap only; a start at hit 99 showed the
  amber never-reached notice; `main`'s v5 doubly-list recording imported with 48 steps
  and no caps. Static demo (`:4173/TraceLab/`): *Window* disabled with the demo hint, and
  three replays stepped. No console or page error and no response of 400 or more on
  either target.
- Verified (M15.5): `make ci` (ruff, `mypy --strict`, 1,200 backend tests at 94 %
  coverage, the extension omitted since it runs inside GDB's interpreter; ESLint, `tsc`,
  785 Vitest tests in 86 files, the normal and demo Vite builds, no contract drift,
  wire schema v6); `make docker-test` (1,028 unit tests in the image build, 160
  integration tests in the hardened sandbox, the preset regression skipped there as
  before); `DOCKER_CONTEXT=default make docker-smoke TRACELAB_PORT=18080` (13 checks:
  UI, AVL trace of 2,490 steps, deterministic addresses, a live leak, the journal, a
  recording window on lines 13–22 with its leak, a 200,000-allocation journal spill
  replayed at the opening, the Memcheck audit, the prebuilt shim, the GDB extension
  handshake with embedded auto-load scripts never run, hardening, no leftover processes);
  and the browser checks above. `make ci`, `make docker-test` and `docker-smoke` were
  rerun after the final-review fixes.
- Fix (after M15.5, CI): the journal spill fetched a fixed 8 laps per
  `-tracelab-journal-spill` reply, 20 MiB of records at the default capacity, which took
  over a second to encode and parse on a fast machine and passed the 3 s per-command
  timeout on GitHub Actions under `pytest-cov` (`gdb did not answer command 31 in time`).
  A page is now bounded at 4 MiB of records (at least one lap): at the default capacity
  each reply is one lap and answers in under 50 ms, and a 200,000-pair `over` run
  completes even with a 0.3 s timeout. The spill integration tests run at a 4,096-record
  capacity (34 laps across two pages, and 14 laps before a window) in under a second, and
  the smoke check keeps 200,000 pairs at the default capacity (the fixture's count now
  comes from stdin). `heap_trace` fails on the trace's own `ErrorEvent` instead of a
  missing snapshot.
- Feature (after M15.5, graph component packing): the physical view laid every
  structure out in one global layout, so in the showcase's `bfs()` the queue's lane
  took rank 0 from `head` and its `head`/`tail` edges cut across the graph's `adj[0..3]`
  lanes. The graph is now split into weakly connected components (`packing.ts`); one
  component keeps the global layout unchanged, and several are laid out one by one
  with their own topology and strategy (manual overrides applied to each, organic ones
  settled on a headless `cose`) and packed into disjoint boxes (`layoutPlan.ts`):
  stacked and left-aligned, with lone freed or leaked cards in rows below, or side by
  side when every structure is a tree (union-find forests). Boxes cover badges,
  self-loops and bent edges; components are ordered by their lowest-addressed root, so
  they never swap between steps. Lone cards now go through the packer too: the old grid
  spaced rows 48 px apart, so a union-find root's self-loop reached into the card
  above. The camera also frames the graph above the legend, which hid the queue's last
  node. Tests: partitioning, anchors and order, extents, packing, single-component
  parity over every fixture and mode, and the showcase's 139 stops with both the graph
  and the queue live (disjoint, graph first, the graph unmoved while only the queue
  changes).
- Verified (graph component packing): `make fe-lint fe-type fe-test fe-build
  fe-build-demo` (807 Vitest tests in 88 files; main bundle +1.6 kB gzip). Browser on
  `make dev`: the showcase at step 173 in *Physical Memory (Pointers)* shows the graph
  above the queue with no crossing edges, and on all 53 stops with a filled queue the
  two components' Cytoscape boxes (labels included) are disjoint and no card is under
  the legend; the union-find (node table and parent array), AVL, leak and
  use-after-free, doubly and circular list presets showed no intersecting component
  boxes on any sampled stop. No console or page error and no response of 400 or more.
- Decisions (M16, 2026-12-12). Counting starts at `main` (`--toggle-collect=main`), so
  the dynamic loader and libc start-up stay out of every figure. The tab is named
  *CPU & cache*. A profile cut by the time limit is still returned and still drives the
  CPU heat, labelled *partial* everywhere it shows. The profile is on demand (like the
  Memcheck audit, through the shared `api/offload.run_in_slot` and the frontend's shared
  on-demand store); nothing is added to traces or recordings, so the wire schema stays
  at v6. The cache geometry is fixed (`--I1=32768,8,64 --D1=32768,8,64
  --LL=8388608,16,64`) so results do not depend on the host, and the frontend only
  prints the geometry the backend reports.
- Inclusive costs (M16). Callgrind's default `--separate-recs=2` names deeper recursion
  levels `fn'2`, and their edges overlap: on the recursion fixture the
  `is_odd'2 → is_even'2` edge alone is 808,254 `Ir` against a program total of 376,426.
  A function's inclusive cost is therefore the sum of the call edges into its bare
  (outermost) name, which is exact even for mutual recursion (`a → b → a`); the fallback
  when no entry edge exists (self plus outermost calls to other functions) is clamped to
  the totals. A unit test removes `(below main) → main` from both recorded fixtures and
  checks the fallback still equals the totals. Real Valgrind records that edge on a
  normal exit, `exit()` in a helper, SIGTERM, SIGSEGV and `abort()`.
- Real-data findings (M16). Callgrind writes `summary:` at the top of the file, so a dump
  cut by the file-size limit looked complete; completeness now requires the trailing
  `totals:` line. `--pid--` log prefixes were not stripped (Memcheck logs too). A
  program that ignores SIGTERM is killed after a 2 s grace and leaves no dump; that is
  reported as a timeout with no profile, never as an empty one. `fib`'s first line is
  its signature line (the prologue), not the opening brace.
- Profiler refinement (M16, 2026-12-13). `LD_BIND_NOW=1` is the default because, with
  lazy binding, the first call to each libc function runs the loader's resolver inside
  `main`: on a 10-line `malloc`/`printf` program `main`'s inclusive cost fell from 4,131
  to 1,916 `Ir` with it on, and both recorded frontend fixtures lost exactly 678 `Ir`
  (`_dl_fixup`, `_dl_runtime_resolve_xsave`, `check_match` rows gone). The request field
  stays optional and the response echoes it, so wire schema v6 is unchanged. On the UI
  side, start-up frames are recognised by shape (no self cost, inclusive equal to the
  totals) rather than by glibc names; the min-share filter keeps a row whose self or
  (trusted) inclusive share reaches the threshold, so `main` is never hidden; the cache
  ⓘ note shows the geometry the backend last reported instead of a frontend copy;
  the distribution bars use CSS only (no chart dependency), with categorical colours
  checked for colour-blind separation on the dark panel. Cache simulation measured
  about 3.1× slower on the matrix traversal fixture.
- Reviewer #1 nuances (M16), documented rather than changed: a line's inclusive cost
  leaves out recursive calls to its own function but can still over-count a mutual
  recursion cycle, so it is clamped to its function's inclusive cost and to the totals;
  inline `fi=`/`fe=` switches split a function's row when it inlines an `always_inline`
  header function (a SIMD intrinsic), which `-O0 -fno-inline` does not prevent; a client
  that disconnects releases its slot while the executor job finishes (pre-existing,
  shared with the audit; the executor's worker count still bounds concurrent runs).
- Review fixes (M16, Reviewer #1): the SIGTERM-ignoring timeout now has its own detail;
  internal errors on the wire carry only the exception type, never a message with host
  paths (the audit too); a partial last line of a capped dump is dropped. Reviewer #2 (no Critical or
  Important findings) noted that a dump stopped by the file-size limit is exactly 16 MiB
  and carries no truncation marker, nor does one cut by SIGKILL mid-write; the reader now
  always drops the text after the last newline, with a test for a file exactly at the
  limit. Its other minor note stays open: the *Simulate cache* checkbox is seeded from
  the last finished profile, so remounting the tab mid-run can show the wrong choice
  until the run ends. Found by the
  gates: the root `npx tsc --noEmit` checks nothing in this workspace (the real gate is
  `npm run typecheck`, `tsc -b`), which hid three type errors in the shared store.
- Arm64 CI (M16). The first PR run failed only on the arm64 leg: `fib` reported 32,837
  calls instead of 21,891, and both timeout fixtures ended in about 0.9 s as "completed"
  with exit code 1. Two `workflow_dispatch` diagnostic runs on a temporary branch showed
  Valgrind 3.22 counting every plain `b` as a call (the 10,946 extra `fib` calls are
  exactly its leaves' `b` to the epilogue; `is_even`/`is_odd` 502/501 for 251/251), the
  shadow stack drifting (`fib -> is_even` charged at `main`'s line 27), and an endless
  `for (;;)` making one never-returning call per pass until Callgrind ran out of address
  space. It is upstream KDE bug 529455, unfixed in releases up to at least 3.28; no
  Callgrind option avoids it (`--separate-recs`, `--toggle-collect`, `--pop-on-jump` and
  `--skip-direct-rec` all tried). Decision (user): flag it in the contract instead of
  patching Valgrind. `ProfileResponse.call_graph_reliable` (no schema bump: profiles are
  not part of recordings) is false on `aarch64`/`arm64`, and the tab then hides *Calls*
  and *Inclusive* with a note; self costs, totals and the CPU heat are unaffected.
  Callgrind's out-of-memory end is now `status: "error"` with a reason (plus the arm64
  hint), and Valgrind's `--pid:tid:` address-space dump, which named sandbox paths, is
  dropped from the program's stderr (Memcheck too). The timeout fixtures loop on a
  conditional back edge, a new test covers `for (;;)` on both architectures, and the
  smoke check asserts exact call counts only where the flag holds.
- Known limits (M16): profiling starts at `main`, so constructors and `atexit` handlers
  are not counted; the function table keeps the 64 costliest functions; `Ir` counts
  instructions, not time, and the simulated cache is not the host's CPU; a program that
  ignores SIGTERM returns no profile on timeout; on arm64 only self costs and totals
  are shown, and an endless `for (;;)` runs Callgrind out of memory instead of into the
  timeout.
- Bundle (M16): the normal `index-*.js` is 547.83 kB (+18.97 kB against `main`'s 528.86 kB;
  gzip 170.49 kB, +4.95 kB): the tab, its tables and model, the CPU heat and the shared
  store. CSS 73.45 kB (+0.46 kB); `monaco-*.js` unchanged. No new dependency;
  `uv.lock` and `package-lock.json` are unchanged, and recordings are untouched.
- Browser verification (M16), `playwright-core` with the installed Chromium (headless,
  1440×900, a fresh context per section), 34 checks. `make dev` (`:5173`): the four
  visualizer tabs fit one row with no clipped label; on the recursion fixture an
  `Ir`-only profile showed 376,426 `Ir`, `fib` hot at 96 % and no *Simulated* figure;
  both tables sorted by name, calls (`fib`'s 21,891 first) and self, ascending on a
  second click; clicking `fib` flashed line 6 and a hot line flashed its line; CPU heat
  painted 22 lines, and an edit disabled *CPU* with its reason, fell back to *Steps* and
  marked the profile outdated. With *Simulate cache* the note read the reported geometry
  (`I1 32 KiB 8-way · D1 32 KiB 8-way · LL 8 MiB 16-way · 64 B lines`), the cards showed
  simulated L1 and LL miss rates and `by_cols` led by simulated L1 misses. The timeline
  slider kept its left edge and width while scrubbing. Static demo (`:4273/TraceLab/`):
  the backend notice in the tab, no *Run profile* button, *CPU* disabled with the demo
  reason, a stable slider and zero `/api/` requests. No console or page error and no
  response of 400 or more on either target.
- Verified (M16): `make ci` (ruff, `mypy --strict`, 1,259 backend tests at 94 % coverage;
  ESLint, `tsc -b`, 848 Vitest tests in 93 files, the normal and demo Vite builds, no
  contract drift, wire schema v6); `make docker-test` (1,074 unit tests in the image
  build, 173 integration tests in the hardened sandbox with 1 skipped as before);
  `DOCKER_CONTEXT=default make docker-smoke TRACELAB_PORT=18080` (15 checks, among them
  the Callgrind profile: 400,333 `Ir` with `fib` called 21,891 times, and a simulated
  cache with D1 misses of 262,144 by rows against 4,194,304 by columns, LL the same,
  the reported geometry, no host path in the response, no leftover processes and no
  seccomp change); and the browser checks above. `make be-test`, `make docker-test` and
  `docker-smoke` were rerun after the Reviewer #2 fix and the arm64 fix; the arm64 view
  (note shown, *Calls* and *Inclusive* hidden, totals and CPU heat intact) was checked in
  the browser by flipping `call_graph_reliable` on a real `/api/profile` response.
- M17 report export is frontend only and reads what the stores already hold; the one
  session-layer change is the on-demand store's `pending` source, so an export awaits a
  matching audit or profile already in flight instead of aborting it. Coverage is
  reported as *Recorded-stop coverage* (code lines inside function bodies that a stop
  reached), never as statement or branch coverage, and carries a caveat in step-over
  mode, with a window or for a partial trace. PDF is printed from a hidden `srcdoc`
  iframe sandboxed `allow-same-origin allow-modals` (no `allow-scripts`), never from
  `window.open`, so no popup blocker fires after the awaited runs; the dialog keeps a
  *Print / Save PDF* button for browsers that refuse a print not tied to a click.
- Verified (M17): `make ci` (ruff, `mypy --strict`, 1,269 backend tests at 94 % coverage;
  ESLint, `tsc -b`, 1,019 Vitest tests in 113 files, the normal and demo Vite builds, no
  contract drift, wire schema v6). The report ships as a 63.65 kB lazy chunk (22.55 kB
  gzip); the main chunk grew by 1.63 kB (0.66 kB gzip). Browser checks on `make dev`
  with the quicksort and leak presets: auto-run progress 1/3 → 3/3, the print iframe
  removed after printing with no sandbox warning, all six download formats saved (the
  CSV ZIP passes `python3 -m zipfile -t`, JSON and SARIF parse, SARIF uris relative to
  the buffer name), an outdated badge after an option change, cancel leaving the
  finished sections exportable, and no console or page errors. On the static demo
  bundle (`make fe-build-demo`, `make fe-preview-demo`) the trace is *Ready*, audit and
  profile are *Needs backend* with their checkboxes disabled, and the HTML exports.
  The LaTeX output was not compiled: no TeX distribution was available on the host.
- Valgrind audit pass 1 (fix branch, wire schema v6 unchanged), from an audit of
  `valgrind/`: Memcheck and Callgrind runs are cancellable (`run_valgrind` polls the
  slot's cancel event every 50 ms; `run_in_slot` passes it keyword-only, and a cancelled
  request keeps its slot until the worker stops, releasing it on a second cancellation,
  with `CancelledError` always propagated), so server shutdown no longer waits up to
  17 s for a profile. `run_valgrind` owns the limits (`valgrind_limits`), falling back to
  `prlimit(2)` after spawn when `prlimit(1)` is missing instead of failing with
  `FileNotFoundError`. Memcheck no longer calls an out-of-memory or cut-off report clean:
  Valgrind's out-of-memory message gives `status: "error"`, and `is_clean` needs a closed
  XML and the xtree heap totals. The xtree report is read only up to its last newline
  (`read_whole_lines`, shared with Callgrind). The Callgrind reader ignores an empty
  `totals:` / `summary:` (which had hidden Callgrind's out-of-memory error and zeroed
  every inclusive cost) and drops a call, with its `cfi=`, whose cost line is malformed.
  Line 0 costs count toward `user_self` but never become a line row. Log cleaning also
  strips the bare workspace path. One reported issue was a false positive: a `fi=`
  file holds across `fn=` (Callgrind switches back with `fe=` before the next `fn=`,
  and `callgrind_annotate` reads it that way), now pinned by a test.
- Review fixes (Valgrind audit pass 1): a program that never allocates is clean again
  (Valgrind writes a whole `totals: (null)` line and no cost records, now read as zero
  heap totals, while a cut line is still never read); Valgrind's out-of-memory message
  only makes an audit an error when the report is not whole, so a program printing it
  cannot; the Memory Audit tab shows a completed report's "cut off" detail (the
  *Incomplete* tone when nothing was found) and still lists diagnostics on
  `status: "error"` and `status: "timeout"`; a cancelled audit or profile returns before it compiles; a job that
  fails after its request was cancelled is logged instead of left unretrieved. Deferred:
  cancelling on an HTTP client disconnect (Starlette never cancels a plain handler), and
  a `calls=` line with an unreadable count still turning its call cost into self cost.
- Verified (Valgrind audit pass 1, after the review fixes): `make ci` (ruff, `mypy
  --strict`, 1,302 backend tests at 94 % coverage; ESLint, `tsc -b`, 1,024 Vitest tests
  in 113 files, both Vite builds, no contract drift) and `DOCKER_CONTEXT=default make
  docker-smoke TRACELAB_PORT=18080` (every check passed, including the Memcheck audit,
  the Callgrind profile, the hardening checks and no leftover `gdb` / `valgrind`
  processes).
- GDB and trace audit (fix branch, wire schema v6 unchanged), from an audit of `gdb/` and
  `trace/`: program output cut inside one read now ends with `[output truncated]` (a
  character the cut splits becomes U+FFFD, and the final read flushes an incomplete
  trailing character). A session that fails while being built closes its pty and
  selector, and the engine enters it before wiring the inspectors. A write to a full GDB
  stdin pipe runs the cancel/deadline guard, bounded by the command timeout, instead of
  spinning. MI lines are buffered in linear time (a multi-megabyte spill page was
  re-copied and re-scanned on every 64 KiB read). The journal spill hands each lap out
  once, so laps already fetched no longer count against
  `alloc_journal_spill_max_records` (they did until the next fetch, which could set
  `LOST_OVERFLOW` early when the cap is close to one lap). `_`-named functions in the
  source are user frames again: they had been left off the call stack, so their depth
  was one short, which merged their executed lines into the caller's scope history and
  skipped the finish-and-re-step off their closing brace (new fixture
  `underscore_helper.c`). A `??` frame counts as `main` returning only when a step from
  `main` stops there, not after finishing a library frame called from `main`. The
  source is parsed once per trace instead of three times, and an unused registry field
  is gone.
- Sandbox and API audit (fix branch, wire schema v6 unchanged), from an audit of
  `sandbox/` and `api/`: a session workspace is removed even when the program left
  directories without permissions or nested them thousands deep (on the image's Python
  3.12 `shutil.rmtree` raised `RecursionError` out of the session). gcc's
  diagnostics are drained as they come and capped at 64 KiB, keeping both ends: 244
  bytes of nested macros made it emit 77 MB, all buffered by the backend; `-fmax-errors`
  does not limit warnings. gcc is reaped when its limits cannot be applied. Process
  limits reserve 24 tasks for every other session slot (`TRACELAB_SESSION_TASK_RESERVE`)
  and the program's limit never exceeds GDB's hard limit: with four sessions starting
  together, programs wanting 20 threads had got as few as none. `pids_limit` went from
  256 to 512 to keep the fork-bomb margin. Any `Transfer-Encoding` is refused and bodies
  are counted as they arrive (`Transfer-Encoding: Chunked` had passed unchecked, and so
  had a chunked body beside a `Content-Length` under h11). The trace socket enforces
  `max_request_bytes` itself (close code 1009), and `make dev` passes it to uvicorn. A
  failed lazy shim build is retried by the next trace, and the `getline` wrapper no
  longer reads a size the program left unset. The hidden `POST /api/analyze/memory`
  alias is gone.
- Verified (sandbox and API audit): `make ci` (ruff, `mypy --strict`, 1,380 backend tests
  at 94 % coverage; ESLint, `tsc -b`, 1,024 Vitest tests in 113 files, both Vite builds, no
  contract drift), `DOCKER_CONTEXT=default make docker-test` and `DOCKER_CONTEXT=default
  make docker-smoke TRACELAB_PORT=18080`. Known flake, also on `main`: on a development
  host, a Memcheck run of a crashing program occasionally hangs until its 8 s timeout
  (`test_segfault_reports_signal_and_invalid_write`); the cause was not established.
- Backend re-audit (fix branch, wire schema v6 unchanged), four remaining findings. Every
  `prlimit(1)` flag is capped at the parent's hard limit, not only `--nproc`: on a host
  with a lower `RLIMIT_AS`, `RLIMIT_CPU` or `RLIMIT_FSIZE` the program had never started,
  and the trace still ended `completed` with no step. A server shutdown landing between a
  session's claim and its work, or dropping a queued job, is answered as a busy server
  (503 with `Retry-After`, or close code 1013 for a trace) instead of an unhandled
  `RuntimeError` or a stray `CancelledError`. `WindowOutcome.start_reached` is true only
  when a step was recorded: a stop-only window had reported it for a program that died in a
  constructor. `SCHEMA_VERSION` stays 6 because the wire shape is the same and the field
  now matches what the contract already documented ("no snapshot was recorded"). The
  fourth was a false positive, again: Callgrind 3.25.1 never leaves a `fi=` file in effect
  before a bare `fn=` (it writes `fe=` first), so the reader is unchanged; only the note
  that `-fno-inline` rules out inlined headers was wrong.
- Review fixes (backend re-audit): only a closed registry reads as a shutdown, so a worker
  thread that cannot start is a logged error again and the call the pool had queued never
  runs; `claim()` names the shutdown instead of full slots; a trace shut down before its
  first event closes with 1013; a cancellation that meets a dropped teardown propagates;
  and `inferior_address_space_bytes()` applies the hard limits. Open: the report and the
  window notice do not explain a stop-only window whose program died before `main`, the
  report's "stop was never reached" note can never show (`stop_line` is only sent when the
  stop was reached), and a teardown after the pool closed runs on the event loop.
- Verified (backend re-audit): `make ci` (ruff, `mypy --strict`, 1,404 backend tests at
  95 % coverage; ESLint, `tsc -b`, 1,024 Vitest tests in 113 files, both Vite builds, no
  contract drift) and `DOCKER_CONTEXT=default make docker-smoke TRACELAB_PORT=18080`.
- Verdict audit (backend re-audit, wire schema v6 unchanged), 12 findings in `inspect/` and
  `analysis/`: 7 confirmed, 5 partly right, plus one bug found on the way.
  *False leaks:* raw heap words are dropped after any write through a pointer, however it is
  spelled; a callback that keeps memory is looked for in every library call that runs one
  (`qsort`, `bsearch`, typedef'd function pointers); `ops.put(s)` and `pick()(s)` count as
  calls through an expression, which pins more blocks and, for a helper stepped over, gives
  more `inconclusive` steps; unnamed struct members no longer hide their pointers; the exit
  report reads live blocks afresh when the last line may have changed them.
  *Bounds:* a pointer to an array is judged by its block, not by the row length, and is
  listed among the locals; a subscript of a block smaller than one element is reported.
  *Display:* each unnamed member is one opaque `<anonymous N>` field; an `int (*mat)[4]` or
  function pointer member is no longer drawn as a copy of its struct; a freed buffer still
  held by a struct member is never read again. *Parsing:* line numbers follow gcc (`\r`
  ends a line, `\f` does not), declarations after a directive or a compound literal stay in
  scope, and `return a * b;` is no declaration. *Speed:* only `FREED` addresses are sent to
  the in-GDB crawl (with 2,000 freed blocks, 3.1 ms per crawl became 0.14 ms).
  Known limits: a callback read from a struct member (`qsort(v, n, s, ops->cmp)`) is not
  recognised, and a local whose type is an untagged struct is assumed to hide a pointer.
- Verified (verdict audit): `make ci` (ruff, `mypy --strict`, 1,604 backend tests at 95 %
  coverage; ESLint, `tsc -b`, 1,024 Vitest tests in 113 files, both Vite builds, no
  contract drift), `DOCKER_CONTEXT=default make docker-test` and `DOCKER_CONTEXT=default
  make docker-smoke TRACELAB_PORT=18080`.
- Backend sweep (verdict audit follow-up, wire schema v6 unchanged), seven findings in
  `heap/`, `sandbox/`, `api/`, `dwarf/`, `contracts/` and `scripts/`:
  *API:* an `Origin` header that is not a valid URL (`http://[::1`) is refused like a
  foreign one instead of failing the handshake with HTTP 500.
  *Values:* a `long double` past `DBL_MAX` is sent as text (`"1e+400"`) instead of `null`,
  which broke the array view.
  *Demo recordings:* the generator writes the envelope's `window: null`; the committed
  files predate it and load unchanged, so they were not regenerated.
  *Types:* a typedef counts as a struct, `S *` or `S **` only when nothing but stars follows
  the struct body in `ptype`. Arrays (`typedef struct Node Pair[2]`), function pointers that
  return a struct and triple pointers had been read as the struct itself, which drew garbage
  nodes and reported a live block held by `pair[1].next` as leaked.
  *Freed blocks:* a live struct is no longer shown as freed because a pointer member is not
  8-byte aligned (`cur = &data[1]`), is a `char *` first member, sits at page offset `0x010`,
  or is an ordinary `next` first member once the heap reaches page `0x410`. Known limits: a
  release out of the journal's sight is missed when the encoded link happens to be aligned,
  and an integer first member equal to the block's page number (1029 in page `0x405`) still
  reads as metadata.
  *Allocator shim:* a program that defines its own `strdup`, `strndup`, `getline`,
  `getdelim`, `vasprintf` or `realpath` links again (it had failed with an undefined
  `__real_*`), with exact tracking through the wrapped `malloc`. Beside a user `vasprintf`,
  the blocks libc's `asprintf` returns are untracked.
  *Signals:* a handler that allocates just as a wrapper returns no longer leaves the journal
  marked in flight, which had made every later leak check `inconclusive`.
  Open: a struct member spelled `struct Node ***` is still read by the crawler as a table of
  `struct Node *`, which can draw a garbage node (a typedef of it is not); and a struct local
  of a function that returned stays drawn for `orphan_retention_steps` stops with whatever
  later calls write there.
- Verified (backend sweep): `make ci` (ruff, `mypy --strict`, 1,698 backend tests at 95 %
  coverage; ESLint, `tsc -b`, 1,024 Vitest tests in 113 files, both Vite builds, no
  contract drift), `DOCKER_CONTEXT=default make docker-test` and `DOCKER_CONTEXT=default
  make docker-smoke TRACELAB_PORT=18080`.
- Review of the backend sweep (wire schema v6 unchanged), six older misreadings fixed:
  *Writes:* the second `=` of a chained initializer (`void *old = tab[1] = b;`) counts as a
  write through a pointer, so a block stored that way is no longer reported leaked.
  *Bounds:* declarators in parentheses (`int (*ft[2])(int) = {up, up};`,
  `int (*pa[3])[4] = …`) are declarations: their dimensions had been judged as subscripts
  and reported out of bounds.
  *Locals:* a callback spelled `struct Node *(*make)(int)` shows the function it holds; it
  was read as a struct value and showed its own stack address.
  *Dangling locals:* a freed block marks every local data pointer to it, also one declared
  through a typedef of rows (`Row *b`, `Rows c`) and a `void *`.
  *Callbacks:* a callback handed to a library through a variable (`qsort(v, n, s, order)`)
  is judged like one handed by name. One that passes a block on through a pointer of its own
  had let that block be reported leaked.
  *Packed structs:* a live packed struct whose own `next` is misaligned is no longer shown
  as freed. DWARF does not mark packing, so `dwarf/alignment.py` reads member offsets with
  `ptype /o`, and a struct it cannot prove naturally laid out counts as unaligned. Known
  limits: a packed struct laid out exactly like an unpacked one cannot be told apart, and a
  first member that points at a misaligned *member* of a packed struct (an `int *`, which C
  leaves undefined) can still read as metadata.
  The `(*hook)(n)` item left open here was fixed by the final sweep below.
- Verified (sweep review): `make ci` (ruff, `mypy --strict`, 1,753 backend tests at 95 %
  coverage; ESLint, `tsc -b`, 1,024 Vitest tests in 113 files, both Vite builds, no
  contract drift) and `DOCKER_CONTEXT=default make docker-smoke TRACELAB_PORT=18080`.
- Final backend sweep (`fix/backend-final-sweep`, wire schema v6 unchanged), five findings
  plus two bugs found on the way:
  *No user code while judging:* GDB runs with `may-call-functions off`, and source
  expressions with a side effect are never sent: `putenv((*maker)())` had run `maker`
  twice, `tab[i++]->v` stepped `i` twice and `a[i <<= 1]` changed `i`. A value made
  through a pointer counts as computed, so its block is pinned.
  *Calls through pointers:* `(*hook)(n)`, `table[i](n)`, `(*ops->cb)(n)` and members named
  like libc functions are stepped into in `into` mode, and `pick()(n)` enters what it
  calls (a function returning a function pointer had been missing from the index). In
  `over` mode the leak pass treats such a call as unseen code. A line that keeps entering
  library code with debug info is stepped over after 32 hops instead of ending the trace.
  This closes the `(*hook)(n)` item left open by the sweep review.
  *tcache:* a numeric first member equal to the block's page number (1029 in page `0x405`)
  is only a suspect; the chunk's first 16 bytes must hold a whole safe link and a key past
  the user address space, and the members in the second word must have changed since the
  block was last seen live.
  *Guards:* an access after `&&`, `||`, `?` or in the body of an `if`/`while`/`for` on its
  line is reported only when its conditions prove that it runs (`analysis/evaluation_guards.py`);
  a wrong guard (`i <= 4`, `p != NULL` on a freed block) is still caught.
  *Incomplete unions:* a pointer to a union never defined in the program, by tag or by
  typedef, keeps its block reachable (`inconclusive`, never leaked) on both Arch's and
  Ubuntu's GDB (`incomplete_unions.c`); one GDB version names the type, another refuses it.
  *Found on the way:* the step of a `for` header is judged only after the loop's body ran,
  so entering `for (p = q; p; p = p->next)` with a stale `p` is no use-after-free; and a
  callback held in a file-scope variable (`qsort(v, n, s, order)`, `hook(n)` in `over`
  mode) is judged like one held in a local, its type read from DWARF.
- Verified (final sweep): `make ci` (ruff, `mypy --strict`, 1,924 backend tests at 96 %
  coverage; ESLint, `tsc -b`, 1,024 Vitest tests in 113 files, both Vite builds, no
  contract drift), `DOCKER_CONTEXT=default make docker-test` (GDB 15.1 on Ubuntu 24.04;
  227 integration tests, the incomplete-union ones included) and `DOCKER_CONTEXT=default
  make docker-smoke TRACELAB_PORT=18080`. The first `docker-test` run hit the known
  Memcheck flake (`test_segfault_reports_signal_and_invalid_write` timed out at 8 s under
  load); the file passed three times alone and the full integration run then passed.
- Frontend session and report sweep (`fix/frontend-session-report`, frontend only, wire
  schema v6 unchanged), nine of ten review findings fixed. The SARIF one was wrong:
  §3.28.2 allows any non-negative location `id`, `0` included. One more bug turned up on
  the way:
  *Insecure origins:* `crypto.subtle` is missing outside a secure context, so every
  export failed on plain HTTP from a host other than localhost. The source hash now falls
  back to a dependency-free SHA-256 (`model/sha256.ts`, checked against the FIPS 180-4
  vectors and Node's hash).
  *Zero-step traces:* a completed run whose recording window never opened has no frames.
  The dialog had marked it *Not run*, re-run it, and then left the trace out of the report
  without a word. It is now *Partial* (start never reached) and is reported with zero steps.
  *Found on the way:* the backend names `stop_line` only once the stop is reached, so
  "stop never reached" could never be reported. The missed stop is now read from the
  request: *The program ended before the recording window's stop (line N).*
  *Window-aware reuse:* the export awaits a live trace only if it records the same window.
  A live trace of another program or window is *Outdated*, not *Running…*.
  *Dialog guards:* one export runs at a time, so a double click exports once. Nothing is
  delivered after the dialog closes. *Export remaining sections* is offered only when
  something can still be exported: not after the export itself failed, not when every
  checked section failed, and not in SARIF once the audit failed (it used to end in "SARIF
  needs the memory audit section"); the dialog says why instead. A print frame that never
  loads is removed after 30 s and the print rejected, where before it leaked and never
  settled. The unused `reset` action is gone.
  *Navigation:* each step re-derived the whole trace's arrival flags (through the
  run-to-cursor state) and re-joined the output up to the cursor, so a full walk cost
  quadratic time. Both are now cached per frames array. *Continue*, *reverse continue* and
  *run to* scan from the cursor and stop at the first hit.
  *Subscriptions:* the export dialog selects only the fields its section statuses read,
  with the trace's frames by count. Stepping, playback and selection no longer re-render
  it. A streaming trace still does, once per 40 ms flush, because the frame count is
  shown in a cancelled trace's *Partial* note.
  *LaTeX:* `\title`, `\author` and `\date` collapse line breaks like every other
  one-line field.
- Verified (frontend sweep): `make ci` (ruff, `mypy --strict`, 1,924 backend tests at 96 %
  coverage; ESLint, `tsc -b`, 1,063 Vitest tests in 115 files, both Vite builds, no
  contract drift). The first run hit the known Memcheck flake
  (`test_segfault_reports_signal_and_invalid_write` timed out under load); it passed three
  times alone and the full run then passed. In Chromium against `make dev`: step into and
  back, continue and reverse continue over four breakpoint hits, run to cursor, output
  that grows and shrinks with the cursor, a double-clicked *Export* giving one download,
  a SARIF export after a real audit, and a window that never opened shown as *Partial*
  and kept in the Markdown report, with no console errors.
- Frontend visualizer and API sweep (`fix/frontend-visualizer-api`, frontend only, wire
  schema v6 unchanged), eleven review findings fixed. None was wrong; four mattered less
  than reported (noted below):
  *Layouts:* `runLayout` returns a handle, and the canvas stops the layout in flight
  before every step, *Re-Layout* and unmount. Overlapping 220 ms animations no longer
  fight over node positions. Cytoscape's `stop()` emits `layoutstop`, so the handle clears
  its live flag first: a superseded run never frames the camera.
  *Organic layouts:* `cose` cools below `minTemp` after about 688 iterations, so
  `numIter: 1000` never applies and lowering it would only stop the layout early. It is
  unchanged. Instead `organicPositions` keeps up to 64 settled components in a least
  recently used cache keyed by card ids and sizes, seed and links (`randomize: false`
  makes the result depend on exactly these), so a structural step re-settles only the
  components that changed.
  *Subscriptions:* `GraphVisualizer` selects the five frames around the cursor, not the
  frames array, so a 40 ms streaming flush past that window no longer re-renders it.
  *Inspector:* a block lost before the recording window (loss site line 0, step 0) reads
  *Lost before the recording window opened*, not "Lost at line 0 in () · step 0" with a
  button revealing line 0. The unused `node[?leaving]` style is gone.
  *Recordings:* `parseRecording` checks the logical projections (`logical_graph`, top
  level and in `graph`) and every field of the terminal event. `"logical_graph": {}`
  had crashed the visualizer tabs. A terminal with only its kind had crashed the import
  after the workspace was already replaced. v4 and v5 recordings, which have no logical
  graph, still load. `isCompoundElement(null)` is false (only reachable from an
  untrusted recording).
  *Trace connection:* a server terminal closes the socket and settles the connection
  before `onEvent` runs, so a throwing callback cannot add a second terminal. A
  `cancel()` from `onRetry` clears the retry timer (it had left a harmless no-op timer).
  A start request that cannot be sent is a failed attempt. A bare 1013 close before any
  snapshot is retried like a `ServerBusy` frame (the backend still closes with 1013 when
  sending the frame fails) and ends as `ServerBusy` once attempts run out. A frame
  followed by its close still schedules one retry.
  *On-demand requests:* `postJson` reports a cancel during a body read as `cancelled`
  (the on-demand store already ignored those rejections, so nothing showed), and a
  proxy's 502 or 504 as `unreachable`, keeping the status line. The *Memory audit* badge
  counts the diagnostics of timed-out and failed audits, as the panel lists them.
- Verified (visualizer and API sweep): `make ci` (ruff, `mypy --strict`, 1,924 backend
  tests at 96 % coverage; ESLint, `tsc -b`, 1,110 Vitest tests in 116 files, both Vite
  builds, no contract drift). In Chromium against `make dev`, on the Dijkstra, AVL and
  full showcase presets: 120 single steps 15 ms apart, playback at 40 ms (steps 0 to 79),
  and six layout-mode plus six view switches in quick succession. Read from the live
  Cytoscape core, every run settled with no node animating and none outside the canvas.
  After a wheel zoom, the camera stayed put on all 151 steps that kept the drawn
  structure (29 structural steps in between). No console errors.
- Dynamic 1D heap arrays (`fix/dynamic-1d-arrays`, wire schema v6 unchanged). A
  standalone `T *v = malloc(...)` buffer was sized only from the source text, and that
  parser stopped at the first `*`. So `sizeof(int) * n`, `sizeof *v * n`, literal sizes,
  `calloc(5, …)` and `realloc` named no count. Such buffers vanished from *Arrays &
  matrices* or borrowed an unrelated `< n` loop bound: a 3-element block was read as 5
  elements, a `CAP`-sized one was cut short, and `realloc` growth and shrinking were
  never followed. An interior pointer (`v + 2`) read past its block and kept reading
  freed memory after `free(v)`.
  *Fix:* `HeapLedger.extent` returns the tracked block holding an address (its start or
  an interior byte). `inspect/heap_buffers.py` divides what is left of the block by
  `sizeof(T)`, measured once per type, and the arrays pass and the crawler's `int *`
  struct fields use that length first. A released block, or one smaller than one element
  (`malloc(3)` for `int *`), draws nothing. Untracked blocks and an inexact ledger fall
  back to `buffer_bounds.py`, whose `allocation_size_identifiers` now reads every
  argument and drops `sizeof` terms; the `T **` row-size lookup uses it too. A
  `char *` the program never subscripts (a `strdup` string), `void *`, `NULL` and
  single struct nodes stay out of the panel, and struct nodes stay in the pointer graph.
  Struct buffers (`StructArrayReader`) and out-of-bounds proofs are unchanged. The
  empty state names heap buffers (`int *v = malloc(...)`).
- Verified (dynamic 1D arrays): the new `dynamic_1d_arrays.c` integration tests failed
  first on `main` (`literal` read with capacity 5 instead of 3). `make ci` (ruff,
  `mypy --strict`, 1,965 backend tests at 96 % coverage; ESLint, `tsc -b`, 1,110 Vitest
  tests in 116 files, both Vite builds, no contract drift). In Chromium against
  `make dev`, stepping the fixture through all 90 steps: `product[5]`, `deref[5]`,
  `literal[3]`, `zeroed[4]`, `macro[10]`; `bare` going from 2 to 6 elements with
  `realloc` growth, then `shrunk[3]`; `middle[3]` for `product + 2`. Each card left the
  panel on the step after its `free`, and `text`, `opaque`, `tiny`, `none` and `head`
  never appeared. The new empty-state hint rendered, with no console errors.
- Dynamic 1D arrays review (`fix/dynamic-1d-arrays`), four findings fixed:
  *Struct interiors:* an indexed pointer into a heap struct (`&s->hits`, `bag->items`)
  was sized to the end of the struct block, reading the next members and pointer bits as
  elements. `BlockExtent.struct_type` names the struct the crawler found in the block,
  and the sizer leaves such pointers to the syntactic inference, which draws nothing for
  them, as on `main`. Interior pointers into plain buffers (`plain + 4`) keep their
  proven length. New fixture: `heap_struct_interior.c`.
  *Fast path:* `extent` returns in O(1) for addresses outside every tracked block, so a
  stack array passed as `T *` never scans the ledger.
  *Untracked reuse:* a live block of unknown size inside freed memory makes the extent
  unknown, so the buffer falls back to inference instead of being hidden.
  *Nested `sizeof`:* `strip_sizeof_terms` matches the operand's parentheses at any
  depth.
- Verified (dynamic 1D arrays review): the new tests failed first (`first` drawn as
  `int[4]` with pointer bits, `items` as `int[8]`). `make ci` (ruff, `mypy --strict`,
  1,978 backend tests at 96 % coverage; ESLint, `tsc -b`, 1,110 Vitest tests in 116
  files, both Vite builds, no contract drift). Best of three traces of the 24-node AVL
  fixture (2,491 events): 4.48 s, against 5.11 s on `main`.
- Final polish sweep (`fix/final-polish-sweep`, frontend and container only, wire schema
  v6 unchanged). Ten findings were checked against the code. Two were dropped:
  - *Hot-line row keys.* The backend writes one `LineCost` per line, so the keys were
    already unique.
  - *Re-exports in `profileMetrics.ts` and `libcCatalog.ts`.* `Metric` and
    `LibcSymbol` are imported through them.

  Fixed:
  - **Timeline sparklines.** `depthProfile` and `heapProfile` took their peak with
    `Math.max(...values)`, which threw `RangeError` once a recording outgrew the
    engine's argument limit (one argument per step, two for the heap strip). They use
    a loop now.
  - **Splitter.** A drag ended only on `pointerup`. A cancelled gesture or a lost
    capture left the `pointermove` listener attached and the `col-resize` cursor
    stuck. It now also ends on `pointercancel`, `lostpointercapture` and unmount, and
    is ignored while the parent has no width.
  - **Streaming re-renders.** The shell's editor overlays subscribed to `frames`, so
    every 40 ms flush re-rendered the whole app and redrew the editor decorations. The
    editor wiring moved into the leaf `EditorPane`. Execution heat is worked out only
    while it is the heat drawn: `useHeatSources` reports the effective source, which
    falls back to *Steps* when its report is stale. The execution bar and the timeline
    share one breakpoint-hit pass. Incremental caches in `navigation.ts` were left
    out: a flush already copies the frame array.
  - **Recursive arrays.** `findPrevious` matched by name, so a recursive call's array
    was diffed against its caller's copy. It now also matches `frame_depth`, falling
    back to the name for snapshots without it.
  - **Editor reveal.** The reveal effect checked only the upper bound and relied on
    `editorStore.revealLine()` for the lower one. It now uses the same `inRange()` as
    the decoration layers.
  - **Popovers.** The *Trace granularity* dropdown and the *Window* popover reopened
    when a run finished. They now reset while rendering disabled.
  - **Container start.** The entrypoint's workspace wipe failed on `chmod 000`
    directories left on a persistent mount by a killed run, so the container refused
    to start. Each directory is now unlocked before it is deleted.
  - **Image build.** `apt-get update` and `install` are retried up to three times, 5 s
    apart, with a fresh index, against security mirrors that are mid-sync.
  - **Cleanup.** `isIncluded()` was removed: only its tests called it, and its cases
    now run through completion. `themeForegroundFor()` moved into the theme test, and
    18 internal-only symbols are no longer exported.
- Verified (final polish sweep): each frontend fix started from a failing test.
  `make ci` passed (ruff, `mypy --strict`, 1,978 backend tests at 96 % coverage;
  ESLint, `tsc -b`, 1,127 Vitest tests in 119 files, both Vite builds, no contract
  drift). `make docker-smoke` passed on a rebuilt image. A bind mount holding nested
  `chmod 000` directories and a read-only directory with a symlink was tested twice:
  `main`'s entrypoint refused to start (`find: cannot delete`), and the new one wiped
  the mount and started. The retry loop, run under `dash` with a fake `apt-get`,
  continued after one failure and exited 1 after three.
- Browser check (final polish sweep): in Chromium against `make dev`, 16 checks
  passed. The baseline on `main` failed the cancel, popover and re-render checks.
  - *Splitter:* a drag resized the pane. Releasing capture mid-drag or a
    `pointercancel` reset the cursor, and later moves were ignored.
  - *Popovers:* both stayed closed after a run.
  - *Streaming:* a 732-frame `avl-rotations` run took 38 React commits. `VisualizerPanel`
    received new props 2 times, against 28 of 29 commits on `main`.
  - Heat and the active line followed scrubbing, with no console errors.
- Backend analysis safety (`fix/backend-analysis-safety`, backend only, wire schema v6
  unchanged). Six audit findings, each reproduced end to end or by a failing unit test
  first:
  - **Same-line rebinding.** GDB stops before a line runs, so on
    `p = malloc(sizeof *p); p->id = 1;` the pointer still held the block freed on the
    line before, and the monitor reported a false use-after-free (likewise a false
    out-of-bounds for `q = big; q[5] = 1;` after `q = small`). `analyze_line` now marks
    an access `rebound` when an earlier statement of the line assigns its root or a
    prefix of its base (`q->buf = …; q->buf[3]`), and the monitor skips it. `for`
    clauses are left out, and `p = p->next` is still judged.
  - **Ternary middles.** `_assignment_at` took the `=` in `ok ? x = a[99] : 0;` as the
    statement's own, so `a[99]` lost its `ok` guard. An `=` inside an open `?:` is now
    left to the middle operand, which is read as an assignment under its condition.
  - **Chained stores.** `a = *p = 5;` also walked `*p = 5` as a read, adding a read
    warning and a `uaf_read` taint on `a`. Chains now write every left-hand side and
    read only the rightmost value, into every plain target; `int a = *p = 5;` too.
  - **Null-cast filter.** The evaluator skipped any expression containing `" 0x0)"`, so
    a guard written `p != 0x0` was never evaluated and the guarded warning was dropped,
    while `*(struct Node *) 0x0` and `((struct Node *)0x0)->next` slipped through. A
    regex now matches pointer casts of `0x0` only.
  - **Constructor threads.** Without a window, `threads_spawned` was first consulted
    after step 1, which reported a block handed to a constructor-started thread as a
    definite leak under `complete`. Roots are now hidden before the first build.
  - **Standard typedef casts.** `(uintptr_t)(p)`, `(uint64_t)(p)` and `(bool)(p)` read
    as calls through an expression and pinned the line as a retention line. The cast
    check now uses `c_lexicon.PRIMITIVE_TYPES`, `C_TYPE_MODIFIERS` and a new
    `STANDARD_TYPEDEFS`; an unknown user typedef still reads as a call.
- Verified (backend analysis safety): new fixtures `same_line_rebinding.c` (six false
  warnings and a false taint on `main`, one real use-after-free write now) and
  `constructor_thread.c` (a false definite leak on `main`). `make ci` passed (ruff,
  `mypy --strict`, 2,016 backend tests at 96 % coverage; ESLint, `tsc -b`, 1,127 Vitest
  tests in 119 files, both Vite builds, no contract drift), and so did `make docker-smoke`
  (the evaluator is under `gdb/`). Best of three traces of the
  24-node AVL fixture (2,491 events), interleaved: 3.84–3.99 s on the branch against
  3.78–3.93 s on `main`.
- Backend crawl and arrays (`fix/backend-crawl-and-arrays`, backend only, wire schema v6
  unchanged). Three audit findings, each reproduced by a failing unit test and a real
  gcc/gdb fixture first:
  - **Empty GNU structs.** A pointer to `struct Empty {};` (or a struct holding only a
    zero-length array) made `-tracelab-crawl` call `read_memory` with a zero count. GDB
    raises a `ValueError` for that, which ended the whole trace with a `DebuggerError`.
    A zero-sized block is no longer read; its members, if any, are still formatted
    from the lvalue. The fake `gdb` module now refuses a zero count as GDB does.
  - **Literal- and macro-sized tables.** `S **` tables and `T **` row counts and
    columns were inferred only from frame scalars, so `malloc(3 * sizeof(int *))` or
    `calloc(SIZE, sizeof(struct Node *))` drew nothing: a `#define SIZE` hash table
    was an empty canvas. The arrays pass now asks `HeapBufferSizer` first and infers
    only where the ledger proves nothing. A released table is proven empty and no
    longer read. `StructArrayReader.read` takes the caller's proven length.
  - **Crawl routing.** Any member with `**` in its type was read as a table with
    every `*` stripped, so a `struct Node ***` drew its `struct Node **` table as a
    bogus `struct Node` card. `void *` and `enum E *` targets were typed `"void"` /
    `"enum E"`, which hid their ledger length from a later `int *` view (a guessed
    length of 2 instead of 4). `TypeResolver.pointee_aggregate` strips exactly one
    `*` (two for a table) and names the struct or union behind it, replacing
    `struct_target`. Union members and union tables are still crawled. Every other
    pointee stays an aimed word of its owner for the leak pass.
- Verified (backend crawl and arrays): new fixtures `empty_structs.c` (the trace used
  to end in a `DebuggerError`), `literal_sized_tables.c` (no matrix, no value-struct
  table and no bucket chain used to be drawn) and `crawl_field_routing.c` (a bogus
  node and a guessed buffer length). `make ci` passed (ruff, `mypy --strict`, 2,057
  backend tests at 96 % coverage; ESLint, `tsc -b`, 1,127 Vitest tests in 119 files,
  both Vite builds, no contract drift), and so did `make docker-smoke` (the extension is
  under `gdb/`). The known `test_uninitialised_stack_bytes_are_the_same_every_run` flake
  failed one `make ci` run; it fails 4 runs in 10 on unmodified `main` in the same
  checkout too. 24-node AVL fixture (2,490 stops), interleaved: identical MI command
  counts per verb on the branch and on `main` (23,360), and 4.62–6.59 s against
  4.62–5.47 s wall time, within run-to-run noise.
- Backend tcache heuristic (`fix/backend-tcache-heuristic`, backend only, wire schema v6
  unchanged, allocator journal ABI v2 → v3). Audit finding TL-005, reproduced first by a
  failing real gcc/gdb fixture (`tcache_lookalike.c`) and unit tests:
  - **Live structs taken for tcache entries.** A live `struct { long count; double
    total; }` holding `{page number, -1.5}` (or `{page, -1L}`) looks exactly like a chunk
    freed into an empty tcache bin: a safe link of 0, then a word past the user address
    space. The crawl marked it `freed_via: "tcache"`, the ledger went inexact and false
    use-after-free warnings followed. Skipping the check for journal-tracked blocks, as
    the audit first proposed, would break `hidden_free.c` (blocks freed through a
    `dlsym`'d `free` the journal never sees).
  - **The process's own key.** The shim's constructor now frees one 16-byte chunk through
    glibc and stores the word glibc wrote into its second word, the per-process tcache
    key, in the header (offset 56, formerly zero; 0 = unknown). `JournalBatch.tcache_key`
    → `HeapLedger.tcache_key`. With the key known, `holds_free_list_entry(..., key=)`
    requires that exact 64-bit word, and `shows_free_list_metadata` confirms every match
    on the raw head. Without a key, a block the exact journal tracks is never judged by
    its members.
  - **Portability.** glibc 2.42 (host) sets the tcache up only at the first free, so the
    probe chunk left in its bin sat in front of the tcache struct and `realloc` stopped
    growing the first block in place (`test_realloc_edge_cases`). The shim now allocates
    the chunk again and keeps it (32 bytes, never journaled). glibc 2.39 (the Ubuntu
    24.04 image) left the random key in its allocator stack frames, so
    `journal_uninitialised.c` differed on every container run. The shim clears 4 KiB of
    stack below its frame after the probe.
- Verified (backend tcache heuristic): `tcache_lookalike.c` was drawn as a tcache-freed
  block on `main`; it now stays live with no warning and a `complete` verdict.
  `hidden_free.c` still finds its 5 hidden frees. On both glibc versions a new shim test
  learns a different key in each of two processes past the user address space, with no
  journal record. `make ci` passed (ruff, `mypy --strict`, 2,070 backend tests at 96 %
  coverage; ESLint, `tsc -b`, 1,127 Vitest tests in 119 files, both Vite builds, no
  contract drift), and so did `make docker-smoke` and `make docker-test` (1,802 unit and
  256 integration tests on Ubuntu 24.04 glibc 2.39; 1 skipped: an empty preset set).
  `test_uninitialised_stack_bytes_are_the_same_every_run` passed 10 of 10 runs on the host
  (2 of 10 failed on unmodified `main`) and 6 of 6 in the container. 24-node AVL fixture
  (2,490 stops): identical MI command counts on the branch and on `main` (11,689 commands
  in 11,671 batches), 4.49–4.92 s against 4.57 s wall time, within run-to-run noise.
- Frontend graph layout (`fix/frontend-graph-layout`, frontend only, wire schema v6
  unchanged). Audit findings TL-022 and TL-021, reproduced first by failing Vitest tests:
  - **Sibling subtrees overlapped (TL-022).** `treeLayout` reserved a symmetric
    `total + 0.65·unit` for a binary node's lone child but shifted it by
    `max(0.65·unit, 0.35·total)` to one side, so the subtree spilled past its reservation
    into its sibling's. In the BST 50 / 30 / 70 / 40 / 60 the inner grandchildren 40 and
    60 landed on one row with overlapping cards. Each subtree now records its reach left
    and right of its root; a lone child's shift is added to its side only, siblings are
    packed by those reaches and roots start at their left reach. Symmetric subtrees keep
    their previous positions.
  - **A lone child stayed on the wrong side (TL-021).** `structureKey` hashed edge
    endpoints but not their slots, so a lone child moving from `left` to `right` in one
    step kept the old key and the old layout. Each edge now adds `@slot` to the key.
- Verified (frontend graph layout): new unit tests for the BST, for two wide
  single-child chains (sibling subtree spans disjoint, every child on its side) and for
  the slot-aware key. On the running `make dev`, a real gcc/gdb trace of the BST with a
  lone child flipped `right` → `left` → `right` had no overlapping cards at any of the
  three stops, 40 changed sides with each flip, and the console had no errors. The same
  script with the fix stashed found 40 overlapping 60 and 40 stuck on the right after the
  flip. The AVL rotations preset (732 stops, 61 sampled, up to 9 cards) showed no
  overlapping cards. `make ci` passed (ruff, `mypy --strict`, 2,070 backend tests at 96 %
  coverage; ESLint, `tsc -b`, 1,130 Vitest tests in 119 files, both Vite builds, no
  contract drift).
- Frontend report export (`fix/frontend-report-sarif`, frontend only, wire schema v6
  unchanged). Audit findings TL-006, TL-007, TL-019 and TL-057, reproduced first by
  failing Vitest tests:
  - **A cancel left unreached steps `skipped` (TL-006).** `runMissing` broke out of its
    loop on abort and left every planned step it had not reached at the initial
    `skipped`, which also means "already ready, not planned". The dialog counted only
    `failed` and `cancelled` steps as gaps, so after cancelling a run of audit + profile
    it offered *Export remaining sections* for a report with no section in it (and a
    Markdown export left the unrun sections out without naming them). Planned steps the
    abort never reached are now `cancelled`; `skipped` stays on unplanned steps only.
  - **A cut-off Memcheck report read as a whole audit (TL-007).** The backend returns
    `status: "completed"` with a `detail` when Memcheck's XML was cut off. The section
    status, the report analytics, the auto-run judge and SARIF tested only for
    `timeout`. One helper, `auditPartial` in `audit/auditModel.ts`, now covers both
    cases for all four. The section reads *Partial*, the documents carry the *Partial*
    notice, and the SARIF invocation has `executionSuccessful: false` plus the reason as
    a `warning` in `toolExecutionNotifications`.
  - **A failed re-print was an unhandled rejection (TL-019).** *Print / Save PDF* ran
    `void printHtml(...)`. Its rejection (frame load timeout, a throwing `print()`) now
    shows as *Printing failed: …* in the dialog, and the button stays for another try.
    A later print that succeeds clears the message.
  - **Report edge cases (TL-057).** The heap chart drew its peak dot at the run's
    `peak_bytes`, so on a windowed or `over` trace whose peak no recorded stop held, the
    dot floated above the live curve. `HeapSeries.peak.atStop` now says whether a stop
    held the peak live; when none did, the chart draws the peak as a dashed level.
    The CSV export gains `heap_sites.csv` (the audit's allocation sites with raw byte and
    block counts), which every other format already had. The other TL-057 sub-items
    were confirmed as intended behaviour and left unchanged.
- Verified (frontend report export): 16 new and 4 updated unit tests across `autoRun`,
  `auditModel`, `sectionStatus`, `auditAnalytics`, `sarif`, `traceAnalytics`,
  `svgCharts`, `csv` and the dialog (a new `ExportReportDialog.print.test.tsx`). On the
  running `make dev` in headless Chromium: cancelling audit + profile with no other
  section listed both as *Cancelled*, said *None of the selected sections finished* and
  offered no remainder. With *Source & methodology* also checked, *Export remaining
  sections* downloaded a Markdown report naming both cancelled sections. A full audit
  exported as CSV contained `heap_sites.csv` (`main.c,35,main,1,4096,…`), and a PDF
  export printed with no alert. The console had no errors. `make ci` passed (ruff,
  `mypy --strict`, 2,070 backend tests at 96 % coverage; ESLint, `tsc -b`, 1,146 Vitest
  tests in 120 files, both Vite builds, no contract drift).
- Infra, CI and Docker (`fix/infra-ci-docker`, scripts, compose and workflows only, wire
  schema v6 unchanged). Audit findings TL-012, TL-042, TL-041, TL-043 and the confirmed
  TL-062 sub-items, reproduced first by failing unit tests where testable:
  - **The read-only rootfs check could not fail (TL-012).** `step_hardening` passed when
    `touch /app/probe` failed, but `/app` is root-owned, so uid 10001 gets `EACCES` on a
    writable root filesystem too. The smoke test now reads the `ST_RDONLY` mount flag of
    `/` (`os.statvfs`) inside the container. Against the same image with `read_only:
    false`, the old check passed and the new one fails with *root filesystem is
    writable*.
  - **`TRACELAB_MAX_CONCURRENT_SESSIONS` overrides were ignored (TL-042).**
    `compose.yaml` hardcoded `"4"`; it now reads `${TRACELAB_MAX_CONCURRENT_SESSIONS:-4}`
    like `TRACELAB_CPUS` and `TRACELAB_MEMORY`. The `pids_limit: 512` comment ("above
    what two sessions may fork") stays: four simultaneous fork bombs exceed it, so the
    new comment says that raising the session count also needs a higher `pids_limit`.
  - **Floating action tags (TL-041).** Every `uses:` in `ci.yml` and `pages.yml` is
    pinned to a full commit SHA with its version as a comment (resolved with `git
    ls-remote` and checked with `gh api`). `ci.yml` moves to the `checkout@v7` and
    `setup-node@v7` that `pages.yml` already used, and `setup-uv` stays on v6 (v6.8.0).
    A new `.github/dependabot.yml` proposes weekly grouped `github-actions` bumps. CI
    no longer cancels an in-flight run on `main`, only superseded pull request runs.
  - **An empty presets directory wiped the recordings (TL-043).** `generate` treated
    every recording as an orphan when it found no `*.c` file (a mistyped path). It now
    raises `NoPresetSources` before touching the output directory, and `main` exits 2.
  - **Script nits (TL-062).** `bench_trace.py` exits non-zero on a `CompileErrorEvent`
    instead of reporting `"stops": 0`. `dev.py` brackets an IPv6 host in the Vite proxy
    URL (`http://[::1]:8080`). The smoke test reports a failed or empty `/proc` probe by
    name instead of an `IndexError`, and *could not list processes* instead of
    `leftover processes: []`. `save-portable.sh` writes `TRACELAB_CPUS`,
    `TRACELAB_MEMORY` and `TRACELAB_MAX_CONCURRENT_SESSIONS` into the bundle's `.env`,
    and its `README.txt` names the archive actually written. CI's `apt-get` retries a
    mirror caught mid-sync, like the Dockerfile. The `Makefile` sub-items and the
    digest pinning of the base images and the seccomp download were not bugs
    and are unchanged.
- Verified (infra, CI and Docker): 18 new unit tests across `test_smoke_checks.py` (new),
  `test_dev_supervisor.py`, `test_bench_trace.py` and `test_generate_demo_recordings.py`,
  all failing before the fix. `docker compose config` renders
  `TRACELAB_MAX_CONCURRENT_SESSIONS: "2"` with the variable set to 2 and `"4"` without
  it (the old file rendered `"4"` both times). A dry run of `save-portable.sh` with a
  stub `docker` wrote the five `.env` settings and `tar -xzf custom-name.tar.gz` into
  `README.txt`. The workflow files and `dependabot.yml` parse as YAML. `make ci` passed
  (ruff, `mypy --strict`, 2,088 backend tests; ESLint, `tsc -b`, 1,146 Vitest tests in
  120 files, both Vite builds, no contract drift), and so did `make docker-smoke`, which
  now asserts the mount flag (*hardening: uid 10001, read-only rootfs, …*).
- Batch 1 follow-ups (`fix/batch1-followups`, wire schema v6 unchanged). The post-merge
  audit of the fix waves above found regressions and edge cases. Each was confirmed
  against `main` and reproduced by a failing test first:
  - **Lopsided binary subtrees came out inverted (B1-01).** A parent with several
    children sat over the middle of their row, so in the LL-heavy BST 50 / 40 / 60 / 30 /
    20 the left child 40 landed right of 50 (and 60 left of 50 in the RR-heavy mirror).
    A parent now sits over the midpoint of its first and last child's centres and
    reserves its reach from that point. In a reversed (parent-pointer) forest a lone child
    stays centred, because its slot there is an edge index, not a side.
  - **An unreadable empty struct aborted the whole crawl (B1-02).** The extension built
    the zero-size block's lvalue outside its `try`; it is now one unreadable block.
  - **Released tables and jagged rows (B1-03, B1-10).** A freed `S **` table or `T **`
    matrix that the ledger never sized fell back to a length remembered while it was
    live and was read again; both are now skipped first. Rows proven shorter than one
    element (`malloc(2)` for `int *`) no longer fall through to a frame-scalar guess.
    Each row of a jagged matrix is read to its own length, so a short row is never read
    into the next block, and a triangular matrix is as wide as its last row. A table over
    its cap is still skipped rather than clamped, because a linked table registers a
    container whose capacity would then be wrong.
  - **Comma expressions and written member paths (B1-04, B1-07).** `a = 1, b = c[9];`
    read `c[9]` into `a`, and `p = malloc(sizeof *p), p->id = 1;` judged `p->id` through
    the old `p`. Each top-level comma operand is now its own assignment, run in order.
    Written member paths (`s.p = q; s.p->id = 1;`, `s.p++`, `init(&q->buf)`) and earlier
    declarators (`int *p = malloc(n), v = p[5];`) now count as rebinding.
  - **The frame wipe kept a stack canary (B1-05).** Under GCC's default
    `-fstack-protector-strong`, `clear_allocator_frames` stored the process's random
    canary in the very frame it cleared (`gcc -S` on host GCC 16.2 and the image's GCC
    13.3). It is now `noinline, noipa, no_stack_protector`, which may also explain the
    uninitialised-locals flake that [security.md](security.md) records.
  - **The tcache key could change under the ledger (B1-06).** The reader re-read the
    header word at every stop. It now latches the key on the first attached read and
    marks the journal corrupt if the key changes; the heap takes it once, from a batch
    that is attached and not corrupt.
  - **NULL-cast comparisons (B1-08).** `(p != (void *)0x0) != 0` was never sent, while
    `*(int *) 0x0UL`, `*(int * const) 0x0` and `*(int (*)[3]) 0x0` were.
    `dereferences_null_cast` allows a cast of the NULL address only as an operand of
    `==` / `!=` that nothing dereferences.
  - **Runtime unions as cards (B1-09).** `pthread_mutex_t *` and `union pthread_attr *`
    members reached the union fallback of `pointee_aggregate`; they are now refused, and
    a qualified union typedef still counts as a union.
  - **Report (B1-11 to B1-13).** The *Allocator statistics* table said *at step N* for a
    peak no stop held; it now says *(between recorded stops)* like the chart. A later
    stop with the same bytes puts the peak back on the curve. *Print / Save PDF* opens
    one dialog while a print is pending and clears the last error when retried.
  - **Nits (B1-14 to B1-16).** Casts with qualifiers after `*` are casts, and the
    standard typedef names are no identifiers. A first member wider than 32 bits must
    equal the page exactly to be an empty tcache bin. The shim cache key includes its
    flags and the machine. `dev.py` binds uvicorn to the bare IPv6 literal, the smoke
    test reads whole process names, and the recording generator skips directories named
    `*.c`.
- Verified (Batch 1 follow-ups): 62 new test cases and one updated assertion. Every case
  for a bug failed before its fix. The controls passed already, as they should: a
  parenthesised comma, call arguments, a bare `::1` host, the 50 / 30 / 70 / 40 / 60 BST
  and `tcache_count=0`. A `gcc -S` / `objdump`
  of the shim on the host (GCC 16.2) and in the image (GCC 13.3, `-Werror`) shows
  `clear_allocator_frames` with no `%fs:40` load and no `__stack_chk_fail`. On the
  running `make dev`, headless Chromium traced the BSTs 50 / 40 / 60 / 30 / 20,
  50 / 40 / 60 / 70 / 80 and 50 / 30 / 70 / 40 / 60. Every left child was left of its
  parent and every right child right of it, the keys read in order from left to right,
  no cards overlapped and the console had no errors. `make ci` passed (ruff,
  `mypy --strict`, 2,139 backend tests; ESLint, `tsc -b`, 1,156 Vitest tests in 121
  files, both Vite builds, no contract drift). So did `make docker-test` (1,869 unit and
  258 integration tests in the image, 1 pre-existing empty-parameter skip) and
  `make docker-smoke`.
- Trace error handling (`fix/backend-trace-errors`, wire schema v6 unchanged):
  - **Failures outside the session's `try` (TL-015).** Creating the workspace, the
    compile, the stdin write, the journal and wiring the inspectors ran outside the
    engine's error boundary: an `OSError` there escaped the generator and the socket
    closed with 1011. The boundary is now the whole `TraceEngine.run()` generator. An
    unexpected exception is logged with its traceback and sent as `InternalTracerError`
    with only its class name, like the Valgrind runners; `str(exc)` could carry
    `/sandbox/workspace/...` paths.
  - **Unchecked launch settings (TL-044).** `GdbSession.start` ignored an `^error` to
    `-gdb-set exec-wrapper` (the program's `prlimit` caps), `-exec-arguments` (its stdin
    redirection) and `disable-randomization`. They now fail closed before `-exec-run`.
    Every setup failure names the setting, no longer the full command, whose value could
    be the journal's workspace path or the pty.
  - **Uncancellable compiles (TL-051).** `compile_c` takes the session's
    `cancel_event`, polls it every 50 ms while draining gcc's stderr (and after gcc
    closes it), then stops and reaps gcc. `CompileResult.cancelled` ends a trace
    silently and an audit or profile with its "cancelled" detail. A compile hung on a
    cancelled session held its worker for up to the 5 s compile limit.
  - **Teardown on the event loop (TL-052).** When the worker pool was shut down, or the
    shutdown dropped the queued close, `trace/runner._close` closed the generator inline,
    waiting on the loop for GDB's teardown and the workspace removal. It now closes it on
    a `trace-teardown` thread of its own (not the loop's default executor, which may be
    shut down too) and runs inline only when no thread can start.
  - **Post-implementation hardening (B2-01 to B2-04).** A failed setup command no longer
    puts GDB's reply in the `DebuggerError` either: the message is only the setting (or
    *GDB Python extension unavailable*) and the reply is logged, since GDB may echo the
    extension's path, a workspace path or the pty. A close that outlives its cancelled
    caller has a done-callback that logs its failure, instead of asyncio's *Future
    exception was never retrieved*. `compile_c` checks the cancel event again just before
    spawning gcc, so a cancel during a cold dev shim build starts no compiler. The
    cancelled-compile tests record every `Popen` and cancel their timer.
- Verified (trace error handling): 19 new test cases. Every case failed before its fix,
  for the expected reason: the exception escaped the generator, start() went on to the
  handshake, `compile_c` had no `cancel_event`, the close ran on the loop thread. One
  pre-existing fake `compile_c` gained the new keyword, and two teardown tests now also
  assert the closing thread. The B2 hardening added 4 cases (a cancel during the shim
  build, a late teardown failure with the pool live and shut down, the extension load)
  and tightened the launch-setting case to a reply naming paths; each failed first.
  `make ci` passed (ruff, `mypy --strict`, 2,162 backend tests; ESLint, `tsc -b`, 1,156
  Vitest tests in 121 files, both Vite builds, no contract drift), and so did
  `make docker-smoke`.
- Frontend races and keys (`fix/frontend-race-and-keys`, wire schema v6 unchanged):
  - **Leaf-only value origins (TL-028).** `ArrayCard` applied the leaf frame's
    `value_origins` to any card with the same array name, so a caller-scope `arr` showed
    the leaf's `pivot ← [high]` badge and chip. Cards outside the leaf frame
    (`arrayDepth !== leafDepth`) now show none, like the Inspector's locals. The backend
    had the same conflation: `_value_origins` keyed every frame's arrays by name, so a
    caller's array could stand in for the leaf's when checking a load; it now reads only
    arrays at the leaf's depth. The `quicksort.c` pivot integration test still passes,
    and a probe with `main` also naming its array `arr` resolves the same origin as before.
  - **Badge column height (TL-020).** The stacked-badge height counted one origin per
    slot; it now counts every origin on the slot. The `Math.max(...arr)` spreads stay:
    their inputs are bounded far below engine argument limits.
  - **0-frame stdout (TL-023).** `stdoutUpTo` returned `""` for a run that recorded no
    frame (a window that never opened); it now returns the exit's `stdout_delta`, so
    the I/O drawer shows the program's output. The drawer also counts such a run as at
    its end, so its exit badge shows (F1-02).
  - **Import claim (TL-010).** A file pick and a demo download take one shared claim
    (`recordingIo.beginImport`): a newer import aborts the older one, and each re-checks
    its claim after its read or download, so a slow first file or a slow demo fetch no
    longer overwrites a newer import. `importRecording` asks before it ends a trace that
    started while the file was read. Unexpected errors are still rethrown. Starting a
    live trace (any entry into `connecting`) calls `cancelImport()`, so a file read that
    finishes after a fast run has completed no longer replaces it (F1-01).
  - **Demo loader state (TL-011).** An unexpected error left the demo `loading` (status
    pill and Run slot stuck). A `finally` now settles a load that still owns the store:
    `failed` after an error, `idle` when an imported file took over.
  - **`isObject` and `heap_sites` (TL-024, sub-item 4 only).** `isObject` accepted
    arrays and `isAuditResponse` did not check `heap_sites`. The other sub-items were
    dropped in verification (by design or unreachable).
  - **`WindowBound.hit` cap (TL-055, the reachable sub-item only).** Recording import and
    the persisted workspace window accepted `hit > 1,000,000`, which a rerun then sent to
    a backend that refuses it. Both now enforce `MAX_WINDOW_HIT` (`api/contracts.ts`), which
    the window form uses too.
  - **Duplicate key (TL-009).** The bit-inspector row was keyed `bits`, the same key as
    the row of an unchanged local named `bits`; it is now `:bits`, which is not a C
    identifier.
- Verified (frontend races and keys): 14 new test cases (1 backend, 13 Vitest) and 2
  extended ones. Each failed first for the expected reason: React's duplicate-key error,
  leaked chips and a 48 px instead of 72 px badge column, `""` for the 0-frame stdout,
  accepted array summaries, missing `heap_sites` and `hit: 1_000_001`, the demo stuck in
  `loading` with its fetch never aborted, the older file pick winning, no confirm before
  replacing a live run, a file read replacing a live trace that overtook it, no exit
  badge for a 0-frame run, and the caller's `arr` resolving `pivot` to index 0. The one
  passing control checks that the leaf's own card keeps its origin. `make ci` passed
  (ruff, `mypy --strict`, 2,163 backend tests; ESLint, `tsc -b`, 1,169 Vitest tests in
  123 files, both Vite builds, no contract drift). Live (playwright-core on `make dev`):
  a traced local `bits` opens `BitInspector` (0x00000005) with 0 console errors; an
  imported recording with a caller-scope `arr` and a leaf `v ← arr[1]` shows no chip on
  the caller card while the Inspector keeps `← arr[1]`. With both component fixes stashed,
  the duplicate-key error and the leaked `v = 7` / `v ← [1]` came back. Static demo
  (`vite preview` of `dist-demo`): a file imported during a demo download delayed by 3 s
  stays loaded and the pill reads *Replay · 1 steps*, not *Loading recording…*; a later
  pick still replaces it; 0 console errors.
- Valgrind output and request edges (`fix/backend-valgrind-output`, wire schema v6
  unchanged):
  - **Allocator names from code only (TL-049).** A line's own heap cost (a hidden
    `malloc`) named its callees from the raw source line, so
    `p = malloc(n); /* was calloc(n, 1) */` listed `calloc` too. `parse_xtree_memory`
    now blanks comments and string/char literals over the whole source (after newline
    normalisation, so a lone `\r` inside a comment still ends a line) before numbering it.
  - **Long compiler lines (TL-067).** `HeadTail.text` cut only at line breaks, so
    diagnostics longer than the cap with no newline came back as the bare
    `[output truncated]` marker. It now falls back to whitespace, which keeps every
    character and every workspace path whole for `strip_workdir`; a single token longer
    than half the cap is still dropped.
  - **Non-numeric `Content-Length` (TL-067).** `BodySizeLimit` answered it with 413; it
    is a malformed request, so it now gets 400. uvicorn already refuses it before the
    middleware runs; the guard matters for other servers and the ASGI-level tests.
  - **Stale docstring (TL-067).** `contracts/__init__.py` no longer says "v2".
  - **Inline file across `fn=` (TL-013), no change.** The audit asked the Callgrind
    reader to reset a `fi=` / `fe=` file on `fn=`. The format reference
    (`cl-format.html`) defines `fi=` / `fe=` as the file of the next cost lines and gives
    `fn=` no say over it, `callgrind_annotate` (3.25.1) keeps it across `fn=`, and
    neither writer produces the case: in Callgrind dumps of a `-O2` program with an
    inlined header function and of `ls`, no `fn=` (239 and 366) follows an open foreign
    `fi=` (Callgrind closes with `fe=` or writes `fl=`), and xtree memory reports write
    `fl=` before every `fn=`. The reset would only disagree with Valgrind's own reader,
    so `test_function_after_an_inlined_block_keeps_the_inline_file` stays as pinned.
- Verified (Valgrind output and request edges): 312 new test cases (4 xtree, 1 xtree
  numbering control, 5 guard, 302 `HeadTail` including a 300-limit sweep of cut offsets
  through a repeated workspace path). Each failed first for the expected reason
  (`['free', 'malloc']` for `['malloc']`, 413 for 400, the bare marker for long lines);
  the `\r` numbering control and the single-long-token case passed before the fix and
  pin it. `make ci` passed (ruff, `mypy --strict`, 2,475 backend tests; ESLint, `tsc -b`,
  1,169 Vitest tests in 123 files, both Vite builds, no contract drift), and so did
  `make docker-smoke` (Memcheck audit with 4 allocation sites, Callgrind profile,
  hardening checks, no `gdb`/`valgrind` processes left).
- Post-audit hardening (`fix/backend-valgrind-output`, review of the fixes above):
  - **Line break at the edge (V1-01).** A single over-long `gcc` line that ended in `\n`
    (or began with one) gave `HeadTail` a "line cut" that kept nothing, so the tail (or
    head) came back empty. A break at the very end of the tail or the very start of the
    head is no longer a cut; the whitespace pass runs instead.
  - **Thousands of digits (V1-02).** `BodySizeLimit` called `int()` on the length, which
    Python refuses past 4,300 digits (`ValueError`, a 500). Leading zeros are stripped
    and the digit count is compared with the limit's first, so such a length gets 413
    unread and `000…0123` still counts as 123.
  - **Member calls (V1-03).** `_ALLOCATOR_CALL_RE` matched `ops->free(q)` and
    `pool.free(q)`; it now skips names after `.` or `->`.
- Verified (post-audit hardening): 7 new test cases (2 `HeadTail`, 2 guard, 3 xtree),
  each failing first for the expected reason (an empty tail / head, `ValueError: Exceeds
  the limit (4300 digits)`, callees `free` / `calloc` / `realloc`). `make ci` passed
  (ruff, `mypy --strict`, 2,482 backend tests; ESLint, `tsc -b`, 1,169 Vitest tests in 123
  files, both Vite builds, no contract drift), and so did `make docker-smoke`.
- Dead code and doc drift (`chore/dead-code-and-docs`, wire schema v6 unchanged):
  - **Two security-doc errors (TL-066).** `security.md` §7 and `architecture.md` §3.2
    said an audit or profile whose client disconnects frees its slot while Valgrind runs
    on; `run_in_slot` sets the cancel event and keeps the slot until the worker has
    stopped. The in-GDB extension's write list now names the overflow bit it ORs into the
    journal header's `lost` word.
  - **Other drift (TL-066).** `tsc -b --noEmit` (plain `tsc --noEmit` checks no file) and
    `fe-build-demo` in the CI gate; `bind_now` in `ProfileRequest` / `ProfileResponse`;
    a v6 recording example that `parseRecording` accepts (`heap_exit` and `window` on
    the terminal); CPU heat in the active metric and the `| CPU` toggle label; four
    Callgrind smoke profiles, 400,000 journaled events, the 15 s profile budget and
    `profile-XXXX` workspaces; the demo's *Export report* and *CPU & cache* status;
    `Escape` outside the editor; the scripts, feature folders and modules missing from
    the maps; ledger address reuse through `record_allocation`; two shipped M17
    follow-ups removed from the open list.
  - **Backend dead code (TL-064).** `MiTransport._aux_readers`, `ALLOCATING_KINDS`,
    `LostFlag.CHILD` (the shim defines no such bit; the reader now masks the `lost` word
    with the bits the shim does define instead of `0xF`), `HeapLedger.__contains__` and
    `reallocate`, `StopEvent.signal_meaning`, the `truncated` key of the
    `-tracelab-crawl` reply and the `capped` key of the `-tracelab-journal-spill` reply
    (the client computes the first and never read the second), and the `POINTER_KINDS` /
    `StructLayout` entries of `type_resolver.__all__`. `MiTransport.alive`,
    `probe_layout`, `LAPS_OFFSET` (imported by the spill tests) and the test-only
    inspection hooks stay.
  - **Frontend dead code (TL-065).** `APPENDIX_IDS`, `MonacoApi`, the `LibcKind` and
    `Scope` re-exports, and twelve generated contract types re-exported by
    `api/contracts.ts` with no importer. The test seams `failureOf`, `profileFailureOf`
    and `intersects` stay.
- Verified (dead code and doc drift): every removed symbol and key was grepped across
  `backend/`, `frontend/`, `docker/` and `docs/` first. The corrected recording example
  was parsed by `parseRecording` with a real v6 frame (the old one is refused). One new
  test pins unknown `lost` bits as ignored (the old mask read them as `CHILD`); the
  extension tests now pin the spill reply's keys. `make ci` passed (ruff,
  `mypy --strict`, 2,483 backend tests; ESLint, `tsc -b`, 1,169 Vitest tests in 123
  files, both Vite builds, no contract drift), and so did `make docker-smoke` (journal
  spill of 200,000 allocations, GDB extension, Memcheck, Callgrind, hardening).
- Export tooltip and heap-chart legend (`fix/export-tooltip-and-chart-legend`, wire
  schema v6 unchanged):
  - **Help notes hidden behind the Export dialog.** The dialog's backdrop and
    each `InfoTip` note are both portalled to `<body>` with `z-50`; React appends a
    nested portal before its parent's, so the note came first in the DOM and lost the
    tie. A shared scale in `components/layers.ts` (`modal` 50, `tooltip` 60) now orders
    every body-level layer, so a note shows above any modal it is opened from and stays
    unchanged everywhere else.
  - **Heap chart legend over the Peak label.** The peak always lies on the
    plot's top edge, and the label was clamped into the legend's strip, so a late peak
    (the AVL preset) printed the label over *Live bytes*. The header now reserves a
    legend band and a Peak-label band above the plot; the label anchors toward the
    plot's inside from the peak's half. The same viewBox check found the last step tick
    and wide byte ticks running off the figure: the end ticks now align to the plot's
    edges and the left margin follows the widest tick.
- Verified (export tooltip and heap-chart legend): the new tests failed first (no
  numeric layer on the dialog; the Peak label overlapping the legend, another label or
  the plot edge on early, middle, late, off-curve and single-stop curves, and drawing
  outside the viewBox). In Chromium on `make dev`, all 14 help notes in the dialog were
  the top element at four probe points each (note `z-index` 60 over the dialog's 50),
  and the AVL HTML report's heap chart had zero bounding-box overlap between legend,
  Peak label, other labels and the plotted marks, on screen and under print media, with
  no console errors. `make ci` passed (ruff, `mypy --strict`, 2,483 backend tests;
  ESLint, `tsc -b`, 1,187 Vitest tests in 123 files, both Vite builds, no contract
  drift).
- Orphan reaping in the Docker integration run (`fix/docker-test-pid1-reaping`, wire
  schema v6 unchanged):
  - **Cause.** `make docker-test-int` ran pytest as PID 1. When a step timed out and GDB
    had to be SIGKILLed before it reaped the program (a slow runner), the dead program,
    which GDB starts in a session of its own, was reparented to PID 1: pytest, which
    never waits for a process it did not start. The zombie stayed for the rest of the
    run, and every later `no_leftovers` teardown failed on it (`tracked=[]`, since
    `_process_exists` skips zombies; `children=[pid]`, since `_children_of` does not).
    No process was alive: the production teardown already kills the program's group, and
    the runtime image's `tini` reaps such zombies.
  - **Fix.** `docker-test-int` runs `tini -g -- pytest`, like the runtime. For the leak
    checks to keep seeing live orphans that would now go to `tini`, the integration
    package makes pytest a child subreaper (`PR_SET_CHILD_SUBREAPER`), on the host as in
    Docker. `live_children()` reaps dead children and returns the live ones;
    `no_leftovers`, `assert_no_leftover_processes` and the Valgrind tests use it.
    `run_trace` records the inferior's pid right after `-exec-run`, so a trace that
    fails on its first step is still checked.
- Verified (orphan reaping): a new test that SIGKILLs GDB mid-step failed first in the
  container with pytest as PID 1 (`assert not [22]`, the zombie inferior), then passed
  with pytest as PID 1 and under `tini`. New tests check that a live orphan is reported
  and a dead one reaped. 20 container runs of the timeout, cancellation and orphan tests
  passed, leaving only `tini` and the shell. `make ci` passed (ruff, `mypy --strict`,
  2,487 backend tests; ESLint, `tsc -b`, 1,187 Vitest tests in 123 files, both Vite
  builds, no contract drift), as did `make docker-test` (2,216 unit tests in the build;
  259 integration tests passed, 1 skipped) and `make docker-smoke`.
- Post-audit (orphan reaping): `test_process_audit.py` is marked `integration` and skips
  off Linux, so it runs in `make docker-test-int` under `tini`; the subreaper fixture is
  a no-op off Linux. `prctl` is called with explicit argument and return types (the
  `PR_GET_CHILD_SUBREAPER` flag passed by address), and `_wait_for` takes a typed
  predicate, with no `type: ignore` left. `make ci` passed (2,487 backend tests, 1,187
  Vitest tests, both Vite builds, no contract drift), as did `make docker-test` (2,213
  unit tests in the build; 262 integration tests passed, 1 skipped) and
  `make docker-smoke`.
- Wave 11, frontend UX and narrow windows (`fix/frontend-ux-and-responsive`, TL-033,
  TL-034, TL-058, TL-059, TL-068; wire schema v6 unchanged):
  - **Escape closes one layer at a time.** Every `useEscapeKey` added its own document
    listener, so one Escape closed a help note *and* the export dialog under it, or a
    popover *and* the bit inspector. One shared listener now calls only the most recently
    opened layer.
  - **Export dialog** (TL-058): focus moves in on open, Tab cycles inside, and focus goes
    back to *Export report* on close (`useModalFocus`); the debugger shortcuts do nothing
    while an `aria-modal` dialog is open (`Ctrl+Enter` could start a trace behind it); an
    appendix is disabled while no section it draws on is selected; unchecking the audit
    under SARIF switches to the PDF the dialog was already showing, so re-checking it no
    longer snaps back to SARIF.
  - **Inspector** (TL-059): a changed local no longer re-keys its row (which remounted
    the inspect button and dropped keyboard focus); the pulse replays by alternating
    between two identical animations. The float rounding warning names the stored row.
    Keeping the bit panel open across frames and runs stays as designed.
  - **Narrow windows** (TL-033, TL-034): below `lg` the frame inspector is a drawer
    over the visualizers, toggled from the header (*Call stack & locals*) and closed by
    Escape. The heap readout slot is 192 / 288 / 400 px by breakpoint and the timeline
    may shrink (`min-w-0`). The editor corner wraps inside its pane, and the toolchain
    badge shows from `lg` on one line.
  - **Edge cases** (TL-068): a one-step recording draws flat strips instead of a
    triangle; `sourcePlace` leaves out an unknown function; graph label offsets count
    only the edges between the same pair; `int (*p) = &x;` reads as `int *p`;
    `useBreakpointGutter` copies line widths only while a breakpoint or a window can
    move, and takes the copy as soon as one appears.
- Verified (wave 11): 26 new Vitest tests failed first for the reasons above, then
  passed. In Chromium on `make dev`: at 1440, 1024, 900, 768 and 640 px no document
  overflow and no control past the viewport or its pane (the timeline is 340 px at
  768 px, was 228 px); below `lg` the drawer opened inside the viewport, listed the call
  stack, opened a local's bits, and Escape closed the bits, then the drawer. At 1440 px
  the export dialog took focus on *Close*, 80 Tab / Shift+Tab presses never left it,
  F10, F11, Shift+F10, F8 and Ctrl+Enter left the step and the run unchanged, the
  appendices followed their sections, SARIF did not come back, Escape closed the *About
  PDF* note and then the dialog, and focus returned to *Export report*; a one-step
  program drew `0,18 0,2.0 1000,2.0 1000,18`; a breakpoint set after an edit moved with
  the next one; the showcase graph rendered in both views. No console errors. `make ci`
  passed (ruff, `mypy --strict`, 2,487 backend tests; ESLint, `tsc -b`, 1,213 Vitest
  tests in 126 files, both Vite builds, no contract drift).
- Post-audit (wave 11): widening the window to `lg` closes the inspector drawer (a
  `(min-width: 1024px)` media listener), so its Escape layer never outlives it and
  narrowing again does not reopen it. Which appendices a selection offers is one rule,
  `appendixOffered` in `report/model/reportTypes.ts`, used by the dialog and applied by
  `buildReport`, so a JSON export's `options.appendices` and `appendices` never list one
  the dialog shows disabled and unchecked. The Escape stack's cleanup removes a layer
  only if it is still listed. `make ci` passed (2,487 backend tests; 1,215 Vitest tests
  in 126 files, both Vite builds, no contract drift).
- Wave 12, frontend accessibility (`fix/frontend-a11y`, TL-030, TL-035 – TL-039,
  TL-060, TL-061; wire schema v6 unchanged):
  - **Keyboard.** A radio group or tab list is one Tab stop: the arrow keys, Home and
    End move focus and the choice, skipping disabled items (`components/rovingFocus.ts`,
    on *Heat*, the profile filters, the graph view and the visualizer and I/O tabs). The
    pane splitter is a focusable `separator` with its position in percent; the arrows
    move it 2 %, Home and End jump to its limits, and only the primary button drags.
    *Enter* in the *Window* popover applies the window. `Dropdown` keys follow the
    listed, grouped order.
  - **ARIA.** Visualizer and I/O tabs control a `tabpanel` labelled by the selected tab;
    the I/O collapse button reports `aria-expanded`; the stdin field has a name and its
    badge counts UTF-8 bytes. Dropdown group headings use index ids (names such as
    *Trees & graphs* hold spaces, so `aria-labelledby` never resolved). The auto-play
    slider announces the interval (`aria-valuetext`), not its reversed position. An
    empty `OutputDrawer` reads collapsed.
  - **Pointer.** The disabled *Run to cursor* button shows why on hover (a titled
    wrapper; a disabled button gets no pointer events). A pinned help note stays open
    while text inside it is pressed or selected.
  - **Focus and contrast**, measured in Chromium: the stdin field had `outline-none`
    and no focus mark (now an inset ring). Twelve text runs in the touched controls were
    under WCAG AA 4.5:1 and now pass: captions and hints from slate-500/600 to slate-400,
    the primary and chosen fills from sky-600 to sky-700 (hover sky-800), the shortcut
    hint from 70 % to 90 % opacity.
  - **Edge cases.** An untouched *Window* draft follows the window when edits move its
    lines (it showed the old lines, and *Apply* moved the window back); a hit without
    its line is refused. A *Calls*, *Ir / call* or *Inclusive* sort falls back to *Self*
    on an unreliable call graph; *Show all* lifts the 50-row hot-lines cap; the profile
    header says *options changed* while the run options differ from the profile shown.
- Verified (wave 12): 42 new Vitest tests failed first for the reasons above, then
  passed. In Chromium on `make dev` (1440 px): the splitter took focus with a 2 px
  outline, arrows moved it 42 → 46 % (the editor 605 → 662 px), Home / End hit 25 / 70 %,
  a right-button drag did nothing; the visualizer, I/O, *Heat* and scope groups each kept
  one Tab stop and moved with the arrows (*Heat* skipped the disabled *Allocations*);
  the stdin badge read 6 B for `é€\n`; Enter applied `Window: L3 → end`; a drag-selection
  inside a pinned note left it open; all four preset groups resolved their labels; the
  hover over disabled *Run to cursor* landed on its titled wrapper. A contrast pass over
  the touched controls found 12 runs under 4.5:1 and none after the fix. At 900 px the
  inspector drawer, the one-layer-at-a-time Escape, and the export dialog's focus trap
  (z-index 50) behaved as in wave 11. No console errors. `make ci` passed (ruff, `mypy
  --strict`, 2,487 backend tests; ESLint, `tsc -b`, 1,258 Vitest tests in 131 files, both
  Vite builds, no contract drift).
- Post-audit (wave 12): a press inside a help note keeps its pin only if it is a primary
  press on a focused button, and only until the next macrotask or the note closes, so a
  right click can no longer leave the next blur ignored. Collapsed I/O tabs drop
  `aria-controls` (their panel is unmounted). An unselected `Dropdown` opens on the first
  or last option as listed, not as stored. `useSort` judges a header click against the
  sort shown, so after a hidden column falls back to *Self* the first click on *Self*
  flips it. *Show all* in the hot lines holds for the profile it was pressed on; a new
  profile starts at 50 rows again (derived state, no effect). Seven Vitest tests failed
  first. `make ci` passed (2,487 backend tests; 1,265 Vitest tests in 131 files, both
  Vite builds, no contract drift).
- Wave 13, editor C grammar (`fix/editor-intellisense`, TL-040; wire schema v6
  unchanged; editor assistance only, no trace or verdict impact):
  - **Lexing.** A `\` before a CRLF now continues a string or char literal in `lexC`,
    `cCursor` and `cDirectives` (all three ended the literal at the `\n`: `lexC` read the
    next line as code, `cCursor` reported a string after it, `cDirectives` read a
    `#define` out of the literal). In `lexC` a block comment opened on a directive line
    runs past that line instead of leaking `* /` tokens, and `/*` inside a directive's
    literal opens nothing. Block comments in `cCursor` and `cDirectives` were already
    right.
  - **Unreached blocks.** A file-scope compound literal (`Node g = (Node){ … };`) is an
    initializer, not an unnamed function, so it is no longer dimmed or counted as code.
    A function returning a function pointer (`int (*pick(int k))(int) {`) still is one.
  - **Scopes and declarations.** A braceless `for` whose body is a braced statement
    (`for (…) for (…) { … }`) ends its header variable at that `}` (it leaked into the
    next statement); `else`, a `do`'s `while` and initializer braces keep it going.
    Parameters are placed at their declarator, so hovering `item` in
    `f(struct item *item)` shows the parameter, not the tag. A typedef followed by a
    grouped declarator (`Node (*rows)[4]`, `Node (*fn)(int)`) is indexed; `free(*p);`
    stays a call. (Wave 11 fixed the `int (*p)` text; this is the typedef case.)
  - **Completions and signature help.** `if (n) (*p).` lists the members (the condition
    was read as part of the receiver). `ops->free(` and `s.printf(` show no signature
    instead of libc `free` / `printf`. `typedef struct Tag {…} Tag;` lists `Tag` once, as
    the typedef.
- Verified (wave 13): 24 new Vitest tests (lexer, cursor, directives, brace spans, symbol
  index, hover, member access, call context, completions). 19 failed first for the
  reasons above, then passed; the other five are guards that pass before and after (a
  directive literal holding `/*`, a compound literal in a braceless `for`, a function
  returning a function pointer, an outer call around a member call, a same-named typedef
  of another type). The existing tier and detail tests now expect one `DNode` entry. In Chromium on `make dev` (1440 px), with the source pasted into
  Monaco: the hover on `item` in `f(struct item *item)` read `struct item *item`,
  parameter of f(); the hover on `rows` read `Tag (*rows)[4]`, global; `if (n) (*p).`
  offered `key` and `left`; `ops->free(` opened no parameter hints while `free(` showed
  `void free(void *ptr)`; `Ta` listed one `Tag` (typedef); after the nested loop `i` and
  `j` were not offered, inside it they were. A real trace left the file-scope
  `(Pair){ … }` lines undimmed while the uncalled `f()` body was dimmed. No console
  errors. `make ci` passed (ruff, `mypy --strict`, 2,487 backend tests; ESLint, `tsc -b`,
  1,289 Vitest tests in 131 files, both Vite builds, no contract drift).
- Wave 13 post-audit (W13-01, W13-02): the directive loop of `lexC` now ends a `#` line at
  its `//` comment (following `\` continuations inside it) before looking for `/*` or a
  quote, so `#define MASK 0xFF // /* mask` or `#define A 1 // don't` no longer swallows the
  rest of the file. A braceless `for` body now lets a trailing `else` continue it only while
  an `if` opened in that body is unmatched, so in `if (c) for (…) for (…) { … } else { … }`
  the loop variables end at the inner `}`. Three new Vitest tests failed first, then
  passed. `make ci` passed (ruff, `mypy --strict`, 2,487 backend tests; ESLint, `tsc -b`,
  1,292 Vitest tests in 131 files, both Vite builds, no contract drift).
- Wave 14, benchmark-driven performance (`perf/benchmark-driven`, TL-017, TL-053,
  TL-031, TL-054; wire schema v6 unchanged, no trace or verdict change). Every item was
  measured before any code changed; only two changes had a clear win.
  - **Heap ledger indexes (TL-017).** The ledger keeps every address it ever saw (purged
    blocks back stale-pointer replay), and six per-step queries scanned all of them. On
    ordinary traces that is under 1% (glibc reuses freed addresses, so the ledger stays
    small), but a one-line loop that allocates and frees thousands of distinct blocks in
    one step made every later step pay for them. The ledger now keeps per-state indexes in
    first-sight order (`heap/state_index.py`), so a step costs O(active blocks).
    `bench_trace.py`, 3-run medians:

    | Fixture (stops) | Before | After |
    | --- | --- | --- |
    | 2,000 blocks freed in one step, then a loop (4,006) | 4.22 s | 2.78 s |
    | 5,000 blocks (4,006) | 7.57 s | 3.99 s |
    | 10,000 blocks (4,006) | 13.85 s | 5.83 s |
    | 15,000 blocks (4,006) | 19.61 s | 7.91 s |
    | 10,000 struct blocks, then a struct loop (3,009) | 12.60 s | 5.89 s |
    | 24-node AVL (2,624), interleaved 7-run medians | 4.92 / 4.69 s | 4.78 / 4.72 s |
    | malloc/free churn (4,504), interleaved 7-run medians | 3.23 / 3.00 s | 2.91 / 2.99 s |

    The full event streams of 12 fixtures (18,000+ events) are byte-identical before and
    after.
  - **Cytoscape data writes (TL-054).** `reconcile` wrote every surviving node's and
    edge's data on every step, and Cytoscape restyles an element on each write, even of
    identical values. It now writes only changed data. Sweeping all 2,624 steps of an AVL-24
    recording in Chromium (dev build, graph tab, two animation frames per step): data
    writes 74,775 → 1,091, script time 33.8 s → 26.7 s, the final canvas unchanged, no
    console errors. The renderer's image cache (333 card images, 1.15 MB of data-URL
    strings after that run) and the adjacency list spreads (1.77 µs vs 0.29 µs per build on
    a 48-node star) were measured and left alone.
  - **Not changed (TL-053, TL-031).** Dropping `is_argument` / `decl_line` from the
    `-tracelab-frames` reply removes 24% of its bytes on AVL-24 but changed no wall time
    (4.71 / 4.73 s → 4.66 / 4.83 s); the duplicate `live_blocks()` is 0.2% of a profiled
    AVL-24 trace. On a 4,504-frame stream in 20-frame flushes, the cited per-flush passes
    total about 0.5 ms of a 40 ms flush (`runToCursorState` 0.24 ms, `heapProfile`
    0.15 ms, the rest ≤ 0.07 ms); `ExecutionBar` with `Timeline` renders in 1.3 ms per
    flush and 0.9 ms per step in jsdom with development React; Monaco `updateOptions` with
    identical options costs 0.09 ms.
- Verified (wave 14): `test_heap_ledger_index.py` (3 tests: seeded random transitions
  against the full-scan definitions, order included; a reused address keeps its first-sight
  position; purged blocks leave every index) and 3 `reconcile` tests (no write for an
  unchanged step, only the changed node written, a changed edge bend still applied); the
  tests that use the new behaviour failed first, the others are guards. In Chromium on
  `make dev` (1440 px) a live run of the AVL preset completed (732 steps), the graph
  sweep across every step drew the tree with its pointer badges, and no console errors
  appeared. `make ci` passed (ruff, `mypy --strict`, 2,490 backend tests; ESLint,
  `tsc -b`, 1,295 Vitest tests in 131 files, both Vite builds, no contract drift).
- Wave 15, module decomposition (`refactor/large-modules`, TL-063; wire schema v6
  unchanged, no behaviour change). Re-measured on `main`, four production files were over
  500 lines; files between 400 and 500 lines were left alone.
  - `features/graph/layouts.ts` 593 → 140: the tidy tree (`treeLayout.ts`, 155), the
    Sugiyama-lite layout (`layeredLayout.ts`, 134) and the list lanes and ring
    (`listLayouts.ts`, 106) now share types, spacing and container/grid placement through
    `layoutGeometry.ts` (90). `layouts.ts` keeps strategy choice, the majority vote,
    `separate` and dispatch, and re-exports its previous surface, so no importer changed.
  - `inspect/arrays.py` 539 → 241: the element readers the pointer crawler also uses
    (`serialize_compound`, slot parsing, slice expressions, `StructArrayReader`,
    `frame_view`) moved to `array_reads.py` (171); `T **` row-pointer matrices and the
    matrix snapshot shape moved to `MatrixReader` in `matrix_reads.py` (181).
    `ArrayInspector` keeps the passes, struct tables and the linear/fixed pass.
  - Kept whole, now documented in `CLAUDE.md`: `gdb/ext/tracelab_gdb.py` (622, sourced
    into GDB as one stdlib-only file) and `sandbox/shim/alloc_journal.c` (503, one
    translation unit sharing file-`static` journal state, already beside
    `alloc_journal.h` and `alloc_journal_spill.c`).
- Verified (wave 15): every function body moved verbatim (a line diff against the original
  files shows only imports, section dividers and the two `MatrixReader` method names);
  a throwaway Vitest fuzz over 3,000 random graphs found the old and new `layouts.ts`
  identical for all five strategies, `separate`, `layeredRanks`, `chainOrder`,
  `treeChildren` and `chooseStrategy`. In Chromium on `make dev` (1440 px) the AVL,
  Dijkstra, DSU parent array, doubly and circular list presets swept every step of the
  graph tab, and the `int **` and fixed-matrix presets drew their matrices with access
  highlights; no console errors. `make ci` passed (ruff, `mypy --strict`, 2,490 backend
  tests; ESLint, `tsc -b`, 1,295 Vitest tests in 131 files, both Vite builds, no contract
  drift).
- Release prep for 1.0.0 (`chore/release-prep`, wire schema v6 unchanged). No tag existed
  and every version field read `0.1.0`; `backend/pyproject.toml`, `tracelab.__version__`
  (the FastAPI app and `/api/health`), `frontend/package.json` (the report's TraceLab
  version) and both lockfiles now read `1.0.0`. `test_version.py` fails when
  `__version__` disagrees with `pyproject.toml` or `frontend/package.json`. `CHANGELOG.md`
  (Keep a Changelog) records the release; the README clone command names the repository
  and links the changelog. The `v1.0.0` tag follows the documentation audit.
  The pre-release docs audit findings (pass order, module maps, CSP, shim and Callgrind
  caps, CI wording) are fixed in `architecture.md`, `security.md`, the README and changelog.
- Final 68-item audit closures (`chore/release-prep`, wire schema v6 unchanged).
  TL-040: a multi-line `/* … */` comment counts as one space (translation phase 3). In
  `cCursor.scan` it no longer ends a directive line or starts a new line, and `lexC`'s
  `skipBlockComment` restores the `atLineStart` it began with, so `int x; /* a⏎ b */ #x`
  is not a directive in either one (matching `scanDirectives`). TL-017: `LeakDetector`
  cache maintenance iterates `RawWordCache.keys()` and looks each start up in the ledger
  (O(cache), not O(every block ever seen)). `HeapLedger.extent` checks the `ALLOCATED` and
  `LEAKED` indexes first, so a live interior pointer resolves in O(live); only an address
  no live block holds falls back to the full scan over released blocks. The new tests
  that use the new behaviour failed first; the others are guards. `make ci` passed (ruff,
  `mypy --strict`, 2,499 backend tests; ESLint, `tsc -b`, 1,299 Vitest tests in 131
  files, both Vite builds, no contract drift).
