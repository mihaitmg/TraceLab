# TraceLab Architecture

This document describes how a C program travels from the editor to the screen: the
backend execution, inspection and Valgrind pipelines, the v4 wire contract between them,
the real-time memory-safety analyzer, the frontend state, array and graph models, the
editor overlays, the recording file format, and the static demo build.
Security controls are covered in [security.md](security.md); the reasoning behind
individual decisions is recorded milestone by milestone in [PROGRESS.md](PROGRESS.md).

## Contents

1. [Design principles](#1-design-principles)
2. [System overview](#2-system-overview)
3. [Backend](#3-backend)
   - [3.1 Package map](#31-package-map)
   - [3.2 API and session lifecycle](#32-api-and-session-lifecycle)
   - [3.3 Execution pipeline](#33-execution-pipeline)
   - [3.4 GDB/MI transport](#34-gdbmi-transport)
   - [3.5 Stepping and library blacklisting](#35-stepping-and-library-blacklisting)
   - [3.6 Frames and scope-aware locals](#36-frames-and-scope-aware-locals)
   - [3.7 Inspection passes](#37-inspection-passes)
   - [3.8 Heap lifecycle](#38-heap-lifecycle)
   - [3.9 Real-time memory-safety analyzer](#39-real-time-memory-safety-analyzer)
   - [3.10 Valgrind Memcheck pipeline](#310-valgrind-memcheck-pipeline)
4. [Wire contract v4](#4-wire-contract-v4)
5. [Frontend](#5-frontend)
   - [5.1 Module map](#51-module-map)
   - [5.2 Trace client](#52-trace-client)
   - [5.3 State stores](#53-state-stores)
   - [5.4 Array and matrix model](#54-array-and-matrix-model)
   - [5.5 Graph model and Cytoscape layout engine](#55-graph-model-and-cytoscape-layout-engine)
   - [5.6 Memory-safety and audit views](#56-memory-safety-and-audit-views)
   - [5.7 Editor overlays](#57-editor-overlays)
   - [5.8 Recording format](#58-recording-format)
   - [5.9 C IntelliSense](#59-c-intellisense)
   - [5.10 Static demo mode](#510-static-demo-mode)
6. [Testing strategy](#6-testing-strategy)

---

## 1. Design principles

- **Zero hardcoding.** No struct, field or variable name is special anywhere in the
  code. Shapes come from DWARF (`ptype`), C syntax (declarations, subscripts, `for`
  headers, `free()` calls), and runtime pointer topology. Renaming every identifier in a
  program must not change what is drawn.
- **Frame 0 only.** GDB's selected frame never moves. `--frame N` would retarget the
  next `-exec-next` / `-exec-finish`, so caller frames are served from a cache filled
  while each caller was itself the leaf frame.
- **Never build a NULL dereference.** Every pointer passes `is_null_or_invalid_address`
  (`0x0`, `NULL`, `(nil)`, below `0x1000`, unreadable) before any `*(T *)addr`
  expression is constructed, and GDB `^error` results are isolated per expression.
- **Proof over guesswork.** An index badge, a value origin, an out-of-bounds verdict or
  a self-loop is shown only when syntax or memory proves it. Ambiguity yields nothing
  rather than a wrong answer.
- **One source of truth for the wire.** Pydantic models define every message; the
  frontend's TypeScript types are generated from their JSON Schema.
- **Pure view models.** Frontend logic that decides *what* to draw (arrays, graph,
  topology, layouts, audit, safety) is pure TypeScript with unit tests; React and
  Cytoscape only render its output.

## 2. System overview

```mermaid
sequenceDiagram
  participant UI as Browser (traceStore)
  participant WS as /ws/trace
  participant REG as SessionRegistry
  participant ENG as TraceEngine (worker thread)
  participant GDB as gdb --interpreter=mi3
  participant INF as Inferior (target)

  UI->>WS: TraceStartRequest (code, stdin, trace_mode)
  WS->>REG: claim("trace")
  REG-->>WS: SessionHandle (or ServerBusy, close 1013)
  WS->>ENG: stream_trace (one next() per event)
  ENG->>ENG: compile_c (gcc -g3 -O0 -no-pie target.c -lm)
  ENG->>GDB: setup, -break-insert -t main, -exec-run
  GDB->>INF: exec via prlimit wrapper
  loop every user-visible stop
    ENG->>GDB: frames, variables, batched evaluations
    ENG-->>WS: ExecutionSnapshot (schema v4)
    WS-->>UI: snapshot frame
    ENG->>GDB: -exec-step / -exec-next (+ -exec-finish out of libc)
  end
  ENG-->>WS: CompletedEvent | ErrorEvent | CompileErrorEvent
  WS-->>UI: terminal event, then close 1000
```

The audit path is simpler: `POST /api/audit` claims a slot, runs one Valgrind process in
a worker thread and returns an `AuditResponse`. The static demo build
([§5.10](#510-static-demo-mode)) has neither path: it fetches recordings of these streams,
made ahead of time by the same engine, as static files.

## 3. Backend

Python 3.12, FastAPI, uvicorn, Pydantic v2 and `pydantic-settings`. Of `pygdbmi`, only
the MI grammar parser (`pygdbmi.gdbmiparser`) is used. Tooling: `uv`, `ruff`,
`mypy --strict`, `pytest`.

### 3.1 Package map

| Package | Responsibility | Key modules |
| --- | --- | --- |
| `sandbox/` | Workspaces, compilation, rlimits, process-group teardown | `workspace.py`, `compiler.py`, `limits.py` |
| `gdb/` | MI transport, value parsing, session budgets, stepping, frames | `mi_transport.py`, `mi_values.py`, `session.py`, `stepper.py`, `frames.py`, `evaluator.py`, `inferior_tty.py` |
| `dwarf/` | Type and symbol queries through GDB | `type_resolver.py`, `ptype_parser.py`, `symbols.py` |
| `analysis/` | Pure syntactic analysis of the C source (no GDB) | `c_source.py`, `declarations.py`, `scope_filter.py`, `index_cursors.py`, `matrix_access.py`, `buffer_bounds.py`, `value_origins.py`, `index_forest.py`, `memory_access.py`, `pointer_usage.py` |
| `heap/` | Null guards, address windows, heap ledger, tcache detection | `address_space.py`, `lifecycle.py`, `tcache.py` |
| `inspect/` | Snapshot passes over one stop | `classifier.py`, `arrays.py`, `pointer_crawler.py`, `logical_graph.py`, `graph_semantics.py`, `memory_safety.py`, `snapshot_builder.py` |
| `valgrind/` | Memcheck runner and parsers | `runner.py`, `xml_parser.py`, `text_summary.py`, `report.py` |
| `trace/` | Engine, async bridge, session registry | `engine.py`, `runner.py`, `registry.py` |
| `contracts/` | Wire models and JSON Schema export | `snapshot.py`, `protocol.py`, `audit.py`, `schema.py` |
| `api/` | App factory, routes, guards | `app.py`, `ws_trace.py`, `routes_audit.py`, `routes_health.py`, `guards.py`, `services.py` |

### 3.2 API and session lifecycle

| Endpoint | Purpose |
| --- | --- |
| `GET /api/health` | Liveness and capacity (`active_sessions`, `capacity`, `schema_version`); used by the container `HEALTHCHECK` |
| `WS /ws/trace` | One trace session per socket |
| `POST /api/audit` | Valgrind Memcheck audit (also `/api/analyze/memory`, hidden from OpenAPI) |
| `GET /api/openapi.json`, `/api/docs` | OpenAPI document and Swagger UI |
| `/` | The built frontend, when `TRACELAB_STATIC_DIR` is set (the Docker image) |

`create_app()` (`uvicorn tracelab.api.app:create_app --factory`) builds a `Services`
bundle: settings, a `SessionRegistry`, an engine factory and an auditor, so tests can
inject fakes. The lifespan hook calls `registry.shutdown()` on exit, which refuses new
sessions, cancels live ones and waits for their worker threads to unwind.

**Trace socket protocol** (`api/ws_trace.py`):

1. The `Origin` header must match `Host` or appear in `TRACELAB_ALLOWED_ORIGINS`;
   otherwise the socket is closed with 1008 before it is accepted.
2. The client has `ws_start_timeout_sec` (30 s) to send one `TraceStartRequest`. A
   timeout, a validation error or empty source is answered with an `ErrorEvent`
   (`StartTimeout`, `InvalidRequest`, `EmptySourceError`) and close code 1008.
3. `registry.claim("trace")` reserves a slot; when all are taken the client receives
   `ErrorEvent(error_type="ServerBusy")` and close code 1013.
4. Snapshots stream until exactly one terminal event (`completed`, `error`,
   `compile_error`), then the socket closes with 1000.
5. A watcher task sets the session's cancel event the moment the client disconnects;
   anything else the client sends is ignored.

**Async bridge** (`trace/runner.py`). `TraceEngine.run()` is a synchronous generator.
`stream_trace` pulls one event per `next()` call on a registry worker thread, so the
debugger never runs ahead of a slow client (natural backpressure) and the event loop
never blocks on GDB. Teardown also runs on a worker: the cancel event is set first, which
makes an in-flight `next()` return promptly, then the generator is closed under a lock so
`close()` never races `next()`. Closing the generator unwinds the engine's `with` blocks,
which kill GDB and the inferior and delete the workspace.

**Session registry** (`trace/registry.py`). A capacity-bounded dictionary of
`SessionHandle`s (`kind`, `id`, `cancel_event`, `started_at`) plus a `ThreadPoolExecutor`
with one worker per slot. Traces and audits share the bound. Each session owns its cancel
event and its processes; nothing ever reaches into another session.

### 3.3 Execution pipeline

`TraceEngine.run(code, stdin, mode)` (`trace/engine.py`):

1. **Workspace.** `session_workspace()` creates `<workspace_root>/trace-XXXX` with mode
   0700 and removes it however the block exits.
2. **Compile.** `compile_c()` writes `target.c` and runs
   `gcc -g3 -O0 -fno-inline -fno-omit-frame-pointer -no-pie -Wall -o target target.c -lm`
   in its own process group with rlimits and a 5 s timeout. Libraries
   (`Settings.gcc_link_flags`, default `-lm`) come after the source file because the
   linker resolves them left to right; that is what lets `<math.h>` calls on runtime
   values (`sqrt`, `pow`, `atan2`) link. Failure yields a `CompileErrorEvent` whose
   diagnostics have the workspace path stripped.
3. **Session.** `GdbSession` starts `gdb --nx --quiet --interpreter=mi3 target` through
   `MiTransport`, gives the inferior a private pty, and configures GDB in one batch:

   ```text
   -gdb-set confirm off / pagination off / width 0 / height 0
   -gdb-set debuginfod enabled off
   -gdb-set disable-randomization on      # identical addresses on every run
   -gdb-set step-mode off                 # step over functions without line info
   -gdb-set print pretty off / address on / symbol off
   -gdb-set print elements <max_array_elements> / repeats unlimited
   -inferior-tty-set <pty>
   -gdb-set exec-wrapper prlimit --core=0 --as=… --cpu=… --fsize=… --nproc=… --
   -exec-arguments < stdin.txt            # or /dev/null: a read never blocks
   -break-insert -t main
   -exec-run
   ```

4. **Step loop.** For every user-visible stop:
   `FrameInspector.collect()` → `SnapshotBuilder.build()` → yield the snapshot →
   `record_pending_accesses()` → `record_pending_frees()` → `Stepper.step()`.
   The two `record_pending_*` calls run while the program is still stopped *before* the
   line executes; that is what lets a freed block be drawn `[FREED]` on the very step
   its `free()` ran, and lets memory accesses be judged against the state they will see.
5. **Completion.** When the stepper reports termination (or `main` returned into libc),
   `run_to_exit()` deletes breakpoints and continues so final output is flushed; the
   engine yields `CompletedEvent(total_steps, exit_code, signal, stdout_delta)`.
   `TraceAbort` subclasses become `ErrorEvent`s (`TimeoutError`, `StepLimitExceeded`,
   `DebuggerError`); cancellation ends the stream silently.

**Budgets** (all `TRACELAB_*` overridable):

| Budget | Default | Enforced by |
| --- | --- | --- |
| Recorded stops | 5,000 | `Stepper` (`StepLimitExceeded`) |
| Session wall clock | 60 s | `GdbSession.check_budget` on every transport tick |
| One step | 3 s of inactivity | `GdbSession.execute` (an infinite loop on one line) |
| Pipe poll tick | 1.5 ms | `MiTransport` guard callback |
| Program output | 1 MiB per trace | `InferiorTerminal` (then `[output truncated]`) |
| Inspection caps | 256 elements, 16×16 matrices, 64 struct-buffer elements, 48 graph nodes | Inspection passes |

### 3.4 GDB/MI transport

`gdb/mi_transport.py` replaces `pygdbmi.GdbController`, which sleeps between reads,
with a `selectors` loop over non-blocking pipes:

- Every command carries a numeric token, so results are matched exactly; console stream
  records are attributed to the oldest command still awaiting its result (GDB answers
  strictly in order).
- `send_many()` writes a whole batch in one pipe write; `wait_results()` collects all of
  their tokens. `ExpressionEvaluator.evaluate_many()` builds on this: each distinct
  expression gets its own token, and a `^error` on one yields `None` for that expression
  only. Expressions that would dereference a `0x0` cast are never sent.
- The loop wakes every `poll_sec` (1.5 ms) only to run the guard callback (cancellation,
  deadlines); data is consumed as soon as it arrives.
- The inferior's pty is registered as an extra reader, so program output is drained
  continuously and never glues itself onto an MI record. libc line-buffers a tty, so
  output appears step by step.
- `close()` exits GDB, kills its process group and the inferior's group, reaps both and
  closes the pipes.

### 3.5 Stepping and library blacklisting

`gdb/stepper.py`:

- **`into`** (default): `-exec-step` on lines that call a non-libc function
  (`CSourceIndex.has_user_call`), `-exec-next` otherwise.
- **`over`**: always `-exec-next`; every call is one step.
- Any stop outside the user's source file, in a path under `/usr/include/`, `/usr/lib/`,
  `/usr/src/`, `/lib/` or `/build/`, or without line information, is *foreign* and is
  left with `-exec-finish`. When that lands back in the middle of the line it started
  from, the original step command is re-issued, so the rest of the line, including a
  second user call on it, still runs. At most 64 hops per step.
- Reaching the libc entry frames (`__libc_start_call_main`, `__libc_start_main`, `exit`,
  …) means `main` has returned.

`libc6-dbg` is installed in the image so glibc frames carry file names and are recognised
as foreign rather than mistaken for user code.

### 3.6 Frames and scope-aware locals

**Frames** (`gdb/frames.py`). Only the leaf frame is queried
(`-stack-list-variables` on frame 0). Caller frames come from a depth-keyed cache
captured while each caller was the leaf. A suspended caller's variables change only when
a callee writes through their address (`swap(&x, &y)`), so for *address-taken* locals
(found syntactically by `address_taken_names`) the address is captured once and the
value is re-read through `*(T *)(0x7ffe…)` at every deeper stop, still from frame 0. A
caller pointer shadowed by a leaf variable of the same name is kept as `fn#depth:var` so
the pointer graph still sees the reference.

**Scope filter** (`analysis/scope_filter.py`). GDB reports every local from the function
prologue on, including block-scoped variables whose block has not been entered and
declarations whose initializer has not run (stack garbage). A variable is hidden when:

1. `current_line < decl_line`;
2. `current_line` is outside the `{ ... }` block, or the `for` statement, that declares it;
3. `current_line == decl_line` and the declaration has not executed yet in this
   activation (a `for` header counts as executed from its second visit on);
4. it was declared without an initializer and its first assignment has not run.

Declaration lines come from `analysis/declarations.py`, which handles multi-declarator
statements (`int left = 0, right = n - 1;`), pointer declarators, brace-initialized
arrays and `for` init clauses. Executed lines are tracked per *activation*:
`ScopeFilter.sync_call_stack()` starts a fresh set whenever a frame is new, so recursion
does not leak visibility between calls. Variables the parser cannot attribute (macro
expansions) fall back to DWARF declaration lines read through GDB's Python API
(`dwarf/symbols.py`).

### 3.7 Inspection passes

`SnapshotBuilder.build()` (`inspect/snapshot_builder.py`) runs the passes in order. Each
pass is wrapped in a guard: an exception drops only that pass's output, while
`TraceAbort` (cancel, timeout, dead debugger) always propagates.

| Pass | Module | Output |
| --- | --- | --- |
| 0. Allocation results | `memory_safety.py` | Proven byte sizes of blocks allocated by the line just executed |
| 1. Classify | `classifier.py` | Scope-filtered locals sorted by type shape; pointers null-guarded; stack addresses of fixed arrays and structs resolved in one batch; caller locals |
| 2. Arrays | `arrays.py` | 1D arrays, compound (struct) arrays, fixed `T[R][C]` matrices, `T **` row-pointer matrices, struct pointer tables; each with `active_indices`, `access` and `frame_depth` |
| 3. Pointer crawl | `pointer_crawler.py` | BFS over the struct graph, one batched round trip per level; freed blocks replayed from the ledger, never dereferenced; buffers owned by structs (`s->data`) |
| 4. Logical projection | `logical_graph.py`, `graph_semantics.py` | `G = (V, E)` from vertex tables, adjacency lists or index forests; variable roles (vertex, metric, traversal pointer) |
| 5. Value origins | `value_origins.py` | `x = arr[expr]` loads resolved to a slot |
| 6. Memory safety | `memory_safety.py` | `memory_warnings` and per-local `hazards` |

**DWARF type resolution** (`dwarf/type_resolver.py`). Each distinct type spelling costs
at most one `ptype` round trip per session. `ptype_parser.py` extracts the canonical
`struct Tag`, trailing pointer stars and ordered field declarations without interpreting
field names. The resolver answers "is this a struct with links to structs", "is this
field a pointer" and builds canonical dereference casts (`*((struct Node *)0x4052a0)`).

**Address windows** (`heap/address_space.py`). With `-no-pie` and ASLR disabled, text and
data start at `0x400000` and the kernel maps the main stack just below the top of the
user address space. That top is read once from the `[stack]` line of
`/proc/self/maps` and rounded up to a power of two (2^47 on x86-64; 2^48 or 2^39 on
arm64), so the heap/data, buffer and library windows are measured rather than tied to the
x86-64 `0x7f…` range.

**Syntactic analyzers** (`analysis/`, pure Python over a comment- and literal-free view of
the source):

- `index_cursors.py`: a scalar becomes an index badge only when the source proves it
  subscripts that array: it appears inside a subscript chain or a `*(p + i)` offset,
  drives a `for` loop over a function that touches the array, or is assigned from or
  into such a variable (two propagation passes).
- `matrix_access.py`: which `m[row][col]` the current line (or function) touches. For a
  caller's matrix, the expressions are evaluated in frame 0 after `bind_to_scalars`
  substitutes that caller's integer locals; any other identifier makes the access
  unevaluable rather than resolved in the wrong frame.
- `buffer_bounds.py`: the element count of a `T *` heap buffer, from the identifiers in
  its allocation size, `< n` / `n - 1` loop bounds, sibling struct fields or frame
  locals. These lengths are *inferred*. Separately, the byte size of every allocation
  whose size expression is side-effect free is evaluated just before it runs and stored
  as a *proven* extent.
- `index_forest.py`: an `int` buffer encodes a forest when syntax proves self-indexing
  (`p[p[x]]`, `p[i] = i`, `x != p[x]`).
- `value_origins.py`: `x = arr[expr]` is confirmed by re-evaluating the subscript, or by
  the slot being the *unique* element equal to the value (it may have moved in a swap).

**Logical graph** (`inspect/logical_graph.py`). Three shapes, recognised by structure:

1. **Direct vertex table**: an `S **` table (or embedded `S *t[N]`) whose slots point
   at structs that point at each other (a DSU of node pointers). Vertex `i` is slot `i`
   and carries the block's scalar fields, except the field that merely mirrors the slot
   index (`identity_field`).
2. **Adjacency lists**: slot `u` heads a chain of edge nodes; each chain node's first
   scalar field is the destination and its second scalar, if any, labels the edge
   (`weight: 4`).
3. **Index forest**: a self-indexed `int` buffer where slot `i` points to `p[i]`.

Self-loops are dropped except a root's explicit self-reference (`n->parent = n`,
`p[i] == i`). Edge labels are always real field names (`next`, `adj[2]`) or
`field: value`, never fabricated weights. `graph_semantics.py` binds locals to roles
from values and syntax: an index into a vertex-domain array is a vertex; a value outside
`[-1, V]` or equal to ∞ is a metric; a local equal to the active chain node's payload
marks that edge active (`is_active_edge`, `active_metric_label`). Roles are sticky for
the session.

### 3.8 Heap lifecycle

`heap/lifecycle.py` keeps a session-wide `HeapLedger`:

```text
ALLOCATED ──free() observed──▶ FREED ──no longer referenced, later step──▶ PURGED
    ▲                            │                                            │
    └──── allocator returns the same address on the line just executed ◀─────┘
```

- `record_pending_frees()` evaluates each `free(expr)` argument on the line about to run
  (`CSourceIndex.free_exprs`), so the block becomes `FREED` on exactly the next step and
  remembers the expression (`freed_by`).
- A `FREED` block stays drawn on its free step, and on every later step while any
  pointer still references it (`[FREED · DANGLING]`). Its last observed fields and edges
  are replayed; it is never dereferenced again.
- `heap/tcache.py` detects glibc tcache metadata (a safe-linked next pointer
  `(chunk >> 12) ^ next` in the first word, the per-process key in the second) in a block
  previously observed clean. That marks blocks released by a path source-level tracking
  missed (`freed_via: "tcache"`).
- When an allocator hands a released address out again, the old entry is dropped
  (`forget`) or restarted (`reallocate`), so the new owner is not reported as dangling.
- Allocated blocks no longer reached from any root are kept for
  `orphan_retention_steps` (3) stops, because function epilogues briefly drop the only
  reference; after that they are leaks, which the Valgrind audit reports.

### 3.9 Real-time memory-safety analyzer

The analyzer flags use-after-free and out-of-bounds accesses on the line that commits
them, while the trace runs. It has a syntactic half and a runtime half.

**Access analysis** (`analysis/memory_access.py`). `analyze_line()` turns one cleaned
source line into `LineEffects`:

- every dereference (`p->f`, `*p`, `a[i]`, nested chains such as `g->adj[u]->next`) with
  its *base* expression, read or write direction, and the plain local receiving a read:

  ```text
  int stale = gone->id;   member read through `gone` into `stale`
  *slot = v;              dereference write through `slot`
  total += scores[k];     subscript read of `scores` at `k` into `total`
  a[i][j] = 0;            subscript read of row `a[i]`, subscript write of `a[i][j]`
  ```

- the plain variables the line assigns (a later write clears a taint);
- heap allocations whose byte size is side-effect free and can be evaluated beforehand.

`sizeof` operands are never evaluated and `&p->f` / `&a[i]` only compute addresses, so
neither counts as an access. Shapes it cannot follow (casts of expressions, calls
returning pointers) are skipped, not guessed.

**Runtime judgement** (`inspect/memory_safety.py`, `MemorySafetyMonitor`):

```mermaid
sequenceDiagram
  participant B as SnapshotBuilder
  participant M as MemorySafetyMonitor
  participant G as GDB
  Note over B: snapshot N yielded (stopped before line L runs)
  B->>M: prepare(frame, ctx): judge accesses of L
  M->>G: evaluate nested bases level by level (only through valid pointers)
  M->>G: evaluate allocation sizes on L
  B->>B: record_pending_frees(L)
  B->>G: step over L
  Note over B: stop N+1
  B->>M: resolve_allocations(): store proven extents of blocks L returned
  B->>M: observe(): warnings of L, taints, dangling locals
  M-->>B: memory warnings and local hazards
```

- **Use-after-free**: the base pointer addresses a block the ledger holds as released
  (an observed `free()`, or tcache metadata).
- **Out-of-bounds**: a subscript outside `[0, length)` where the length is *proven*:
  DWARF dimensions of stack, global or struct-member arrays and matrix rows (through
  `->` / `.` paths typed by the `TypeResolver`), or the byte size captured when the
  block was allocated. Inferred buffer lengths never produce a verdict.
- Accesses are judged before the line's own `free()` calls are recorded, so the line's
  first accesses see the pre-free state.
- Verdicts surface on the *next* snapshot as `MemoryWarning`s (`line` is the access
  line, not the stop's line). The local that received a value from freed or
  out-of-bounds memory is tainted (`uaf_read` / `oob_read`) until a line in that frame
  assigns it again or the frame returns.
- `dangling` hazards are recomputed at every stop from pointer values: any local holding
  the address of a `FREED`, tcache-detected or `PURGED` block.
- Leaf values come from the frame's already collected variables, so the common
  `p->field` and `a[i]` cost no extra round trip; nested bases are evaluated level by
  level and never on NULL. The 24-node AVL trace costs about 8% more time with the
  analyzer enabled.

**Known limits.** An access on the last line before exit, or one that crashes the
program, has no next stop to report it (the Valgrind audit still does). `free(p);
x = p->v;` on one line is missed. Pointer arithmetic (`*(p + i)`), interior pointers and
casts of expressions are not followed.

### 3.10 Valgrind Memcheck pipeline

`run_memcheck(code, stdin, settings)` (`valgrind/runner.py`) is synchronous and
self-contained; the audit route runs it on a registry worker under the same concurrency
bound as traces.

1. A private `audit-XXXX` workspace; the same `compile_c()` as traces.
2. One Valgrind process, exec'd through `prlimit` (1 GiB address space, because Memcheck
   keeps shadow memory) in its own process group, with stdin from a file or `/dev/null`:

   ```text
   valgrind --tool=memcheck --leak-check=full --show-leak-kinds=all --track-origins=yes
            --num-callers=24 --error-limit=yes --child-silent-after-fork=yes --vgdb=no
            --xml=yes --xml-file=… --log-file=… --xtree-memory=full --xtree-memory-file=…
   ```

3. An 8 s wall clock; on timeout the whole group is killed and `status: "timeout"` keeps
   every diagnostic written before the cut-off.
4. **Parsing.**
   - `xml_parser.py` feeds the XML (protocol 4) to an incremental pull parser and
     consumes each complete top-level element as it closes, so a file cut off mid-write
     still yields every complete record (at most 500). Any input declaring a DTD or
     entity is rejected outright.
   - In XML mode Valgrind suppresses its text `HEAP SUMMARY`, so exact heap totals come
     from the xtree memory report (`text_summary.parse_xtree_totals`). That keeps the
     audit to a single run.
   - Leak categories (`definitely`, `indirectly`, `possibly lost`, `still reachable`,
     `suppressed`) come from loss records; diagnostics carry kind, `what`, `auxwhat`,
     the stack with `is_user_code` frames, and `occurrences` from `<errorcounts>`.
5. **Report.** Valgrind's text log is empty in XML mode, so `report.py` renders the
   familiar human-readable report from the parsed results (it round-trips through the
   text parser), prefixed with Valgrind's own warnings stripped of PID prefixes and
   sandbox paths.
6. `is_clean` holds when nothing timed out or crashed, there are no error records, no
   leaked bytes, and nothing is in use at exit.

## 4. Wire contract v4

All models live in `backend/src/tracelab/contracts/` and inherit `WireModel`
(`extra="forbid"`, defaults always serialized). `contracts/schema.py` emits one JSON
Schema document (`TraceLabContracts`): server-to-client models in *serialization* mode
(defaulted fields are required, so TypeScript types are non-optional), client-to-server
models in *validation* mode. `make contracts` runs `backend/scripts/export_schema.py` and
`json-schema-to-typescript` to regenerate `frontend/src/api/contracts.gen.ts`, which is
committed; `make contracts-check` fails CI on drift.

### Client to server

| Model | Fields |
| --- | --- |
| `TraceStartRequest` | `action: "start"`, `code` (≤ 64 KiB), `stdin` (≤ 64 KiB, optional), `trace_mode: "into" \| "over"` |
| `AuditRequest` | `code`, `stdin` |

### Server to client

`TraceEventMessage` is the union of the four events.

| Event | Fields |
| --- | --- |
| `ExecutionSnapshot` (`event: "snapshot"`) | `schema_version: 4`, `step`, `line`, `source_file`, `call_stack` (outermost first), `arrays`, `graph`, `logical_graph`, `stack_frames`, `value_origins`, `memory_warnings`, `stdout_delta`, `status: "running"` |
| `CompletedEvent` | `total_steps`, `exit_code`, `signal` (`SIGSEGV`, …), `stdout_delta` (output after the last snapshot) |
| `ErrorEvent` | `error_type` (`ServerBusy`, `TimeoutError`, `StepLimitExceeded`, `DebuggerError`, `InvalidRequest`, …), `detail` |
| `CompileErrorEvent` | `stderr` |

### Snapshot building blocks

| Model | Notes |
| --- | --- |
| `ArraySnapshot` | `kind: "array" \| "matrix"`, `elements` (1D) or `rows` + `dimensions` (matrices; an `int **` row that is NULL or freed is `[]`), `is_compound`, `capacity`, `active_indices` (proven cursor → value), `access: MatrixAccess` (`row_var`, `row_val`, `col_var`, `col_val`, `target_repr`), `frame_depth` (index into `call_stack` of the owning frame) |
| `CompoundElement` | One struct element of a value-struct array: scalar `fields`, `label`, `value`, `secondary`, `address` |
| `GraphSnapshot` | Physical `nodes` and `edges`, plus `logical_graph` |
| `GraphNode` | `id` (address or `vertex-i`), `type`, `c_type`, `label`, `fields`, `status`, `is_freed`, `is_dangling`, `pointers` (locals or `table[i]` slots pointing at it), `self_ref_order` (self-referential fields in declaration order), `freed_via: "free" \| "tcache"`, `freed_by` |
| `GraphEdge` | `source`, `target`, `label` (the real field name), `field_order_idx`, `directed`, `is_active_edge`, `active_metric_label` |
| `LogicalGraphPayload` | `nodes`, `edges`, `is_forest` |
| `StackFrames` | Leaf `locals` and `hazards`; `callers: CallerFrame[]` (outermost first: `depth`, `function`, `line` of the call site, `locals`, `hazards`) |
| `LocalHazard` | `kind: "dangling" \| "uaf_read" \| "oob_read"`, `address`, `freed_via`, `line`, `expression` |
| `MemoryWarning` | `kind: "use_after_free" \| "out_of_bounds"`, `access: "read" \| "write"`, `line`, `function`, `expression`, `pointer`, `address`, `freed_via`, `index`, `length`, `target` |
| `ValueOrigin` | `array`, `index` |

### Audit response and versioning

`AuditResponse` carries `status` (`completed`, `compile_error`,
`timeout`, `error`), `is_clean`, `compile_error`, `detail`, `exit_code`, `signal`,
capped `stdout` / `stderr`, the rendered `log`, `heap_summary`, `leak_summary` and
`errors: ValgrindDiagnostic[]` (each with `stack: ValgrindFrame[]`).

**Versioning.** `SCHEMA_VERSION` is bumped whenever a snapshot field is added, removed or
changes meaning; v4 added `memory_warnings` and the frames' `hazards`. The frontend
(`api/contracts.ts`) checks only the discriminator and the version at run time, since the
server validates every model before sending it. A snapshot of any other version raises
`SchemaMismatchError` and is never rendered; the message says whether to restart the
backend (older server) or reload the page (newer server). Recorded fixtures can predate a
field, so newer fields are read through defensive helpers (`callerFrames`, `arrayDepth`,
`memoryWarnings`, `scopeAt`).

## 5. Frontend

React 19, TypeScript 6 (strict), Vite 8 (Rolldown), Tailwind CSS v4, zustand, Monaco
(bundled locally, no CDN loader), Cytoscape.js, lucide icons; Vitest with jsdom and
Testing Library. Monaco and Cytoscape are split into their own chunks.

### 5.1 Module map

| Path | Contents |
| --- | --- |
| `api/` | `contracts.gen.ts` (generated), `contracts.ts` (friendly names, runtime guards), `traceClient.ts`, `auditClient.ts`, `endpoints.ts`, `recording.ts` (recording format v1: build, serialize, strict parse), `demoRecordings.ts` (static demo: recording URL and fetch) |
| `lib/` | `cn.ts`, `demoMode.ts` (`IS_DEMO_MODE`, `REPOSITORY_URL`), `format.ts` (value classification), `cLexer.ts` (comment-, literal- and directive-aware C tokens with positions), `cCursor.ts` (lexical and directive context at a caret), `cDirectives.ts` (`#include` and `#define` scan) |
| `session/` | `traceStore.ts`, `runFailure.ts` (terminal event or refused import → banner model), `navigation.ts`, `frames.ts`, `auditStore.ts`, `workspaceStore.ts`, `editorStore.ts`, `breakpoints.ts` (`(file, line)` lists, edit remapping), `sourceFiles.ts` (recorded file → editor buffer seam) |
| `features/editor/` | `CodeEditor` (Monaco, read-only while a trace is loaded), `ReplayLock` (the *Replay* lock and *Edit source*), `monacoSetup.ts`, `theme.ts`, `decorations.ts` (one builder per layer), `useDecorationLayer`, `useBreakpointGutter`, `codeBlocks.ts`, `coverage.ts` (heat, unreached blocks), `inlineValues.ts`, `hoverValues.ts`, `useValueHover` (runtime value, else static declaration), `useEditorOverlays`, `editorOptions.ts`, `cProviders.ts` (completion and signature-help adapters), `useCIntellisense` |
| `features/editor/intellisense/` | The Monaco-free C IntelliSense engine ([§5.9](#59-c-intellisense)): `types.ts`, `cLanguage.ts` (keywords), `tokenScan.ts`, `declarations.ts`, `symbolIndex.ts`, `scope.ts`, `memberAccess.ts`, `callContext.ts`, `libcCatalog.ts` (header list, symbol lookup, memoized signatures), `libcEntry.ts` (entry type and constructors), `libcDataIo.ts`, `libcDataString.ts`, `libcDataMath.ts`, `libcDataCore.ts`, `libcDataNumeric.ts` (the catalog entries by header group), `cSnippets.ts`, `completions.ts`, `signatureHelp.ts`, `staticHover.ts` |
| `features/controls/` | `ExecutionBar`, `runProgram.ts` (the one Run entry point), `Timeline` with a call-depth profile and breakpoint hit ticks, `shortcuts.ts`, `breakpointActions.ts` (continue, reverse continue, run to cursor, toggle at caret), `timelineMarks.ts` |
| `features/inspector/` | Call stack (clickable caller frames), Locals (diffs, hazard tags) and the bit inspector (`bitView.ts`, `BitInspector`) |
| `features/recording/` | `recordingIo.ts` (export, read, import), `RecordingMenu` (export / import buttons) |
| `features/demo/` | Static demo ([§5.10](#510-static-demo-mode)): `demoLoader.ts` (load state, stale guard, import), `demoCopy.ts`, `DemoBadge`, `DemoRunSlot`, `DemoAuditNotice` |
| `features/arrays/` | `arrayModel.ts`, `ArrayVisualizer`, `ArrayCard`, `MatrixCard` |
| `features/graph/` | `graphModel.ts`, `topology.ts`, `layouts.ts`, `nodeSvg.ts`, `fieldRows.ts`, `cyStyles.ts`, `cyRenderer.ts`, `useGraphCanvas.ts`, toolbar, legend, pointer badges, node inspector |
| `features/safety/` | `memorySafety.ts`, `MemoryWarningBanner` |
| `features/audit/` | `auditModel.ts`, `AuditPanel` |
| `features/visualizer/`, `features/shell/`, `features/io/` | Tabbed visualizer panel (`suggestTab`), splitter, preset picker, status pill, failure banner, stdin and program output drawer |
| `components/` | `Dropdown` (dark listbox), `ErrorBoundary`, `IconButton`, `useDismiss` / `useEscapeKey` |
| `presets/` | Bundled C programs, each traced to completion by the backend before shipping, led by the showcase; `defaultPresetId()`; `recordings.test.ts` checks the static demo's recording of each |

### 5.2 Trace client

`api/traceClient.ts` wraps one `/ws/trace` session:

- every server event is delivered in order through `onEvent`;
- unless `cancel()` was called, exactly one terminal event is delivered. Connection
  failures are synthesized locally as `ServerUnreachable`, `ConnectionLost` or
  `ProtocolError`, so callers have a single completion path;
- reconnection with exponential backoff happens only before the first snapshot (the
  socket never opened, or the server answered `ServerBusy` with close code 1013). A
  stream that drops mid-trace cannot resume, because its debugger session is gone;
- after `cancel()`, which closes the socket and so cancels the server session, no
  callback fires again.

URLs are same-origin: in Docker the backend serves the frontend, and in development the
Vite proxy forwards `/api` and `/ws` while keeping `Host` unchanged, so the backend's
origin check passes.

### 5.3 State stores

All stores are vanilla zustand stores created by factories with injectable dependencies
(socket opener, timers, fetch), so their tests run without a browser or a server.

```mermaid
flowchart LR
  WSP[workspaceStore<br/>code, stdin, preset,<br/>sourceName, breakpoints<br/>persisted] --> RUN((run))
  RUN --> TS[traceStore<br/>frames, cursor, status,<br/>completion, terminal, failure,<br/>origin, playback, selectedFrame]
  FILE[recording file] --> IMP((import)) --> TS
  IMP --> WSP
  TS --> NAV[navigation.ts<br/>step over/into/out/back,<br/>continue, run to]
  TS --> FR[frames.ts<br/>scopes, caller pick]
  TS --> VIEWS[Inspector · Arrays · Graph · Safety banner]
  WSP --> AUD[auditStore<br/>one request, last report + source]
  AUD --> AP[AuditPanel]
  AP --> ED[editorStore<br/>line reveal requests,<br/>caret location]
  ED <--> CE[CodeEditor]
```

- **`traceStore`**: one run at a time. The WebSocket connection lives in the store
  closure, never in React state, so starting or cancelling a run or unmounting a view
  cannot leak a socket. Incoming snapshots are buffered and appended every 40 ms, so a
  2,000-step trace renders smoothly. State: `status` (`idle`, `connecting`, `streaming`,
  `completed`, `failed`, `cancelled`), `frames`, `cursor`, `completion`, `terminal`
  (the event that ended the run, kept for export), `failure` (`compile`, `runtime`,
  `connection`, `schema` or `import`, mapped in `runFailure.ts`), retry notice,
  `traceMode`, auto-play (`playing`, `speedMs` 40–1500, default 350), `selectedFrame`
  and `origin` (`live`, or `import` for a loaded recording). `load(recording)` drops any
  live connection and replaces the trace in one update, bumping `runId` so late events
  of the superseded run are ignored; `reportImportFailure` sets an `import` failure and
  leaves the loaded trace untouched.
- **`navigation.ts`**: time travel over the recording. The backend records every
  user-visible stop, so *step over* skips frames deeper than the current call depth,
  *step out* runs until the current function has returned, and positions past the last
  received frame clamp to it. Breakpoint navigation works on *arrivals*: a stop arrives
  at its line when it is the first stop, enters a new activation (deeper, or another
  function at the same depth), or is on a different line than its activation was last
  seen on. A callee returning to its call site mid-line is therefore not an arrival, and
  a breakpoint in a recursive function stops once per activation and per loop back-edge.
  *Continue* jumps to the next arriving stop that matches a breakpoint (or the last
  frame), *reverse continue* to the previous one (or frame 0), and *run to cursor* to the
  next arrival at the caret's location; with none it does not move, and the button says
  why. Matching goes through a `FrameMatcher` built from `SourceLocation`s.
- **`frames.ts`**: the stack frames of one stop. The leaf is `call_stack.at(-1)` with
  `stack_frames.locals`; suspended callers come from `stack_frames.callers`. A selection
  names a caller by depth and function, survives stepping inside the same callee, and
  lapses once that caller is the leaf again or has returned.
- **`workspaceStore`**: the source, stdin, selected preset, the buffer name
  (`sourceName`, default `main.c`) and the breakpoints, persisted to local storage
  (`tracelab.workspace.v1`; the buffer name and breakpoints are additive fields, so the
  key did not change). Breakpoints are `SourceLocation { file, line }` values kept sorted
  and deduplicated; loading a preset or importing a recording clears them, and editing the
  code remaps them (`remapLines`): lines inserted or deleted above move a breakpoint with
  its statement, a deleted line drops its breakpoint, and none points past the last line.
- **`auditStore`**: one Memcheck request at a time; a newer run or a cancel aborts the
  in-flight request. The last report is kept together with the source it was produced
  from, so `isStale` can tell when the editor has moved on.
- **`editorStore`**: reveal-and-flash requests for the editor from other panels; each
  carries a fresh nonce, so jumping to the same line twice flashes it twice. The editor
  also publishes its caret location here, for run to cursor and `F9`.

`ErrorBoundary` wraps the app: a render exception shows the error and the component
stack, and "Reset view" clears the trace while keeping the code.

### 5.4 Array and matrix model

`features/arrays/arrayModel.ts` is pure and name-agnostic:

- **Cells and bars.** Elements become `Cell`s (numeric metric, ∞ for sentinel integers,
  compound struct elements). An array defaults to bars when at least half its cells are
  numeric and it has at most 48 elements; otherwise cells.
- **Cursors** come only from `active_indices`. A cursor outside `[0, length)` is still
  listed but marked out of bounds rather than placed on a slot.
- **Value origins** (`originSlots`) mark the slot a local was loaded from
  (`int pivot = arr[high];`) with the local's current value.
- **Step diffs.** `changedSlots` and `changedCells` compare with the same array in the
  previous stop, matched by name and shape.
- **Matrices.** `matrixGeometry` uses `dimensions` (an `int **` matrix keeps its full row
  count; missing rows render as dashed "not allocated or freed" slots). `matrixFocus`
  turns `access` into row and column axes with bounds flags and an in-bounds
  `[row][col]` target cell.
- **Ownership.** `groupArraysByFrame` groups arrays by `frame_depth`: the inspected
  frame's arrays first, then each caller's (a helper like `min()` owns none while `main`
  still holds `dp`), and arrays of deeper frames are counted but hidden while a caller
  is selected. `ownerNode` links a struct-owned buffer (`s->data`) to its heap card, and
  `isPointerMatrix` identifies `int **` matrices from the holding local's value.

### 5.5 Graph model and Cytoscape layout engine

The graph visualizer is a pipeline of pure modules ending in a thin Cytoscape adapter:

```text
ExecutionSnapshot ─▶ graphModel.buildViewGraph ─▶ topology.detectTopology ─▶ layouts.chooseStrategy
                         (view, grace, cards)          (shape)                 (+ smoothStrategy)
                                                                                      │
         useGraphCanvas ◀── cyRenderer.reconcile / runLayout ◀── layouts.computePositions
```

**View model** (`graphModel.ts`):

- `resolveView` picks the logical view when the snapshot has a logical projection,
  unless the user chose physical.
- `drawableEdges` drops edges with a NULL or unknown endpoint. Self-loops are kept,
  because the backend only sends a root's explicit self-reference; they are drawn above
  the node.
- `withGrace` keeps blocks that vanished within the last 2 stops without being freed
  (function epilogues briefly drop the only local pointing at them). Retained blocks lose
  their pointer badges and are drawn in a muted tone; a block last seen freed is never
  retained.
- A released block is *dangling* while a local or a live block still points at it.
  Cards get a tone: `live`, `pointed`, `freed`, `tcache` or `retained`.
- Edge labels are the real field names, plus the local bound to the active edge
  (`next (weight = 4)`). `labelOffset` staggers labels deterministically by hashing the
  edge, so labels on crossing chords do not stack.

**SVG cards** (`nodeSvg.ts`, `fieldRows.ts`). Physical nodes are SVG memory cards with a
header (address and C type), one row per field, `⏚ NULL` ground symbols, and
`[FREED]` / `[FREED · DANGLING]` / tcache footers. Logical nodes are circular vertices
showing the index and the metric. GDB renders nested values as text
(`{x = 1, c = 123 '{'}`), so field splitting is quote-aware and bracket-balanced: a char
literal such as `'{'` or `','` never splits a field. All builders are pure string
functions with XML escaping, unit-tested against a strict XML parser.

**Topology** (`topology.ts`) classifies the drawn graph from structure only (degrees,
mutual pointer pairs, cycles, and how many self-referential fields a type declares):
`empty`, `single`, `isolated`, `linear-list`, `doubly-list`, `circular-list`, `tree`,
`forest` (parent pointers, edges reversed), `dag` or `graph`. Header structs that only
point into the structure (`struct Graph { Edge *adj[N]; }`) are *containers*, laid out
beside it. Binary-typed, directed-acyclic shapes are trees: mid-rotation, both the
caller's slot and the new subtree root point at the rotated node.

**Strategy** (`layouts.chooseStrategy`):

| Layout mode | Shape | Strategy |
| --- | --- | --- |
| Auto, logical view | tree, forest, isolated, single, linear list | `tree` |
| Auto, logical view | anything else | `layered` |
| Auto, physical view | linear or doubly linked list | `lanes` |
| Auto, physical view | circular list | `ring` |
| Auto, physical view | DAG | `tree` if binary (a rotation in progress), else `layered` |
| Auto, physical view | cyclic graph | `organic` |
| Auto, physical view | tree, forest, other | `tree` |
| Hierarchical (Tree) | tree-like or list | `tree`, else `layered` |
| Organic (Scattered) | any | `organic` |
| Circular (Ring) | any | `ring` |

**Smoothing.** Some shapes are ambiguous for a single stop: a rotating AVL tree briefly
has the exact shape of a doubly linked list. `smoothStrategy` takes a majority vote over
the recorded stops within ±2 of the current one (ties keep the current strategy), and the
topology chip uses the same vote, so the drawing changes only on real structural changes.

**Placement** (`layouts.ts`, deterministic and pure):

- `treeLayout`: a tidy tree; a binary node's lone child keeps its side, using
  `self_ref_order`.
- `layeredLayout`: Sugiyama-style. Back edges found by a depth-first search are ignored
  for ranking, nodes are ranked by longest path over the remaining edges and spread with
  `NODE_SEP = 48` / `RANK_SEP = 90`, plus `LABEL_RANK_PAD = 40` between ranks when edges
  carry labels (a label along an edge must clear both nodes and the pointer badges above
  the lower one). Isolated 0-degree nodes go to a grid on the right (`gridLayout`), so
  convergent edges such as `2 -> 1` in Dijkstra never collapse nodes into a ball.
- Skip edges (`edgeBends.ts`): longest-path ranking can stack a DAG in one column (one
  node per rank, as Dijkstra's graph is), so an edge that skips ranks would run straight
  through the nodes between them. `computeBends` gives each such edge one
  `unbundled-bezier` control point, pushed just far enough aside for the arc to clear
  every node of the skipped ranks by 28 px: a quadratic arc reaches 2t(1 − t) of the push
  at the chord fraction t, so the push grows with the number of ranks skipped. Each edge
  takes the side that needs the smaller push, and the sides alternate on a tie (the
  column), so overlapping skip edges arc on opposite sides. A skip edge that already
  passes between the nodes stays straight, and every other strategy draws edges straight.
- `laneLayout`: each list chain on its own horizontal lane, ordered by the container
  slot (`adj[2]`) that heads it.
- `ringLayout`: circular lists on an ordered perimeter (`cycleOrder`).
- `organic`: Cytoscape `cose` seeded with the lane layout, followed by `separate()`, a
  radial anti-overlap guard enforcing `MIN_RADIAL = 155` px between card centres.

**Cytoscape adapter** (`cyRenderer.ts`, `useGraphCanvas.ts`):

- `reconcile()` updates the live graph in one `cy.batch`: existing nodes and edges are
  updated in place, new ones are added at computed positions, and vanished ones are
  removed. Stepping never wipes the canvas or moves untouched nodes.
- The layout reruns only when `structureKey` (node ids, card heights and edge pairs),
  the strategy or the layout mode changes. Deterministic layouts are applied through
  Cytoscape's `preset` layout; dragged nodes stay pinned.
- `fitViewport()` frames all elements inside the canvas area left free by the toolbar
  and the badge allowance (padding 48, zoom 0.02–3, never zooming in past 1.15). Framing
  runs in `requestAnimationFrame` after every layout, container resize and step, until
  the user pans or zooms.
- Pointer badges (`head ↓`) are an HTML overlay positioned from `badgeAnchors`, which
  sits them above root self-loops; updates are throttled to one per animation frame.
- Edge styles: `target-arrow-shape: triangle`, `target-distance-from-node: 3` so
  arrowheads stay proud of node borders, plus distinct styles for the active traversal
  edge, dangling references (live → freed) and links stored in freed blocks. A bent skip
  edge (`edge[?bend]`) is an `unbundled-bezier` with its label centred on the arc (no
  stagger). The active edge's label with its bound local stays upright, because it is
  too long to run along an edge between two ranks.
- Bends belong to the layout: they are computed with the positions, kept until the next
  layout, and re-applied by `reconcile()` on every step through `bendKeys` (direction plus
  ordinal), so an edge whose label changes keeps its arc.
- The toolbar holds the logical/physical toggle, the topology chip, zoom buttons and the
  split *Re-Layout / Center* button whose dropdown selects Auto (Default), Hierarchical
  (Tree), Organic (Scattered) or Circular (Ring); the choice persists across steps.

Two Cytoscape pitfalls are guarded by tests. Cytoscape injects an unlayered
`.__________cytoscape_container { position: relative; }` rule that beats Tailwind's
layered utilities, so the container is `h-full w-full` inside an `absolute inset-0`
wrapper and never positioned with Tailwind utilities. Node styles keep
`background-opacity: 0`, because the SVG image is not the background colour.

### 5.6 Memory-safety and audit views

- **`memorySafety.ts`** turns `memory_warnings` into view models: a title and sentence
  per warning, gutter markers (`tl-safety-uaf-*` in rose, `tl-safety-oob-*` in amber,
  matching the audit's colours) and hazard badges for Locals rows (`data-hazard`).
  `MemoryWarningBanner` overlays the bottom of the editor; clicking a warning reveals its
  line.
- **`auditModel.ts`** derives the verdict, leak categories, heap balance (allocs, frees,
  bytes in use at exit), diagnostics grouped by category, user-code locations and editor
  markers from an `AuditResponse`. `AuditPanel` renders summary cards, the categorized
  diagnostics with clickable stack frames, and a drawer with the raw report. The editor
  draws audit markers only while it still holds the audited source.

### 5.7 Editor overlays

Monaco draws whole-line `className` backgrounds under the text, `inlineClassName` on text
spans and injected text as spans of its own; the glyph margin, line numbers and the
line-decoration strip are separate margin overlays, and the overview ruler is a canvas
with lanes. Two concerns collide only when they share one of these channels, so every
layer owns its own, and a pure builder in `decorations.ts` produces each one
(`useDecorationLayer` keeps one decoration collection per layer):

| Layer | Channel | Classes | Overview ruler | `zIndex` |
| --- | --- | --- | --- | --- |
| execution (active and previous line) | whole-line background; glyph lane Right | `tl-active-line`, `tl-prev-line`, `tl-active-glyph` | Full | 10 |
| audit (Valgrind) | whole-line background; glyph lane Center | `tl-audit-{error,warn}-{line,glyph}` | Right | 20 |
| safety (live use-after-free / out-of-bounds) | whole-line background; glyph lane Center | `tl-safety-{uaf,oob}-{line,glyph}` | Left | 30 |
| flash (click to jump) | whole-line background (animation) | `tl-flash-{tone}` | — | 40 |
| breakpoints | glyph lane Left | `tl-bp-glyph`, `tl-bp-glyph-current` on the active line | Center | — |
| breakpoint hint (hover) | glyph lane Left | `tl-bp-hint` | — | — |
| lane reservation | glyph lanes Left, Center, Right (`persistLane`) | `tl-lane-reserve` (empty) | — | — |
| heat | line-decoration strip | `tl-heat-1` … `tl-heat-5`, with a tooltip | — | — |
| unreached | text opacity (multi-line inline class) | `tl-unreached`, with a hover message | — | — |
| inline values | injected text after the active line | `tl-inline-values` | — | — |

- Only the first four layers paint whole-line backgrounds. Their tints are translucent and
  `zIndex` stacks them flash > safety > audit > execution, so a hazard stays visible on
  the active line.
- The glyph lanes are fixed: Left = breakpoints, Center = diagnostics, Right = the
  execution arrow. Monaco widens the glyph margin for every lane in use, so the lane
  reservation keeps all three alive for the editor's lifetime and the gutter never changes
  width while stepping. `decorations.test.ts` asserts each builder's channel set, so a new
  layer that takes another's channel fails CI.
- Heat bars and glyph dots are `::before` pseudo-elements, because Monaco sizes the
  decoration elements inline.
- **Breakpoints in the gutter.** A click in the glyph margin toggles a breakpoint (a dot
  appears on hover), `F9` toggles one at the caret. Monaco's `setValue` destroys
  decorations, so breakpoint positions are never read back from Monaco: content changes
  are remapped by the pure `remapLines` and written to `workspaceStore`.
- **Heat.** For every line of the buffer, the stops on it up to the cursor, levelled 1–5
  on a logarithmic scale against the hottest line of the whole recording, so scrubbing
  the timeline grows the heat and the scale never shifts. The tooltip reads
  `Line 13 · 19 stops so far · 19 in the recording`.
- **Unreached blocks.** `codeBlocks.ts` finds function bodies and statement blocks from
  the `cLexer.ts` token stream: braces inside comments, string and char literals and
  directives never count, and neither do brace initializers, compound literals,
  struct / enum / union bodies or anything at file scope that is not a function body. A
  block with at least one interior line is dimmed when no recorded stop falls strictly
  between its braces. Dimming is computed over the whole recording, only when the run is
  not live and only while the editor holds the recorded source, and its hover says
  "No recorded stop in this block": calls made from library code (a `qsort` comparator)
  and every call in `over` mode leave no stops, so it never claims the code cannot run.
- **Inline values.** The active line's end shows the values of the variables it mentions
  at the current stop (`arr[j] = 43 · j = 2 · pivot = 19`): locals, and array cells whose
  subscripts are plain names or numbers. Nothing else is shown, because nothing else is
  recorded exactly.
- **Hover values.** A Monaco hover provider resolves a word in the activation of the
  function the hovered line belongs to: the caller picked in the call stack when it runs
  that function, otherwise the innermost activation of it. A function that is not on the
  stack never shows a value; its words fall back to the static declaration hover of
  [§5.9](#59-c-intellisense).
- Every overlay is keyed by `(file, line)`. A frame's `source_file` is a sandbox path; it
  reaches the editor buffer through the `FileMapper` of `sourceFiles.ts`
  (`singleSourceMapper` today, as every request carries one source), so multi-file
  workspaces need no change in the overlays.

### 5.8 Recording format

A trace can be exported as a self-contained JSON file (`.tracelab.json`, named
`tracelab-<preset or "program">-YYYYMMDD-HHMMSS.tracelab.json` in UTC) and replayed
later without a backend:

```jsonc
{
  "format": "tracelab.recording",      // fixed discriminator
  "version": 1,                        // envelope version, bumped on breaking envelope changes
  "schema_version": 4,                 // wire schema of every frame
  "created_at": "2026-12-06T09:05:03.000Z",
  "sources": [{ "name": "main.c", "code": "…" }],   // exactly one today; an array so multi-file needs no v2
  "stdin": null,
  "preset_id": "quicksort",            // null for the user's own program
  "trace_mode": "into",
  "status": "completed",               // completed | failed | cancelled
  "frames": [ /* ExecutionSnapshot, verbatim as received */ ],
  "terminal": { "event": "completed", "total_steps": 312, "exit_code": 0, "signal": null, "stdout_delta": null }
}
```

`parseRecording` (`api/recording.ts`) treats the file as untrusted and checks, in order:

1. the size (at most 64 MiB, measured before parsing, and checked on the `File` before it
   is read);
2. valid JSON (a truncated file fails here, never as a shorter trace);
3. `format`; then `version` (a newer integer version asks to update TraceLab, anything
   else is "not a TraceLab recording"); then `schema_version` (another wire version asks
   to re-record from the source);
4. the envelope: a non-empty `sources` list of `{ name, code }`, `stdin` and `preset_id`
   strings or null, `trace_mode` and `status` from their enums, `created_at`;
5. at least one frame, and every frame's top-level shape: `event`, `schema_version`,
   integer `step` and `line`, `source_file`, a string `call_stack`, `arrays`, `graph`
   nodes and edges, `stack_frames` with `locals`, `hazards` and every caller's `depth`,
   `function`, `line`, `locals` and `hazards`, `value_origins`, `memory_warnings` and
   `stdout_delta`. The first fault names its step and field path, for example
   "Step 1 of this recording is malformed (stack_frames.callers[0].locals).";
6. the terminal event: null, or `completed`, `error` or `compile_error`.

Unknown envelope keys are dropped, so additive fields need no version bump. Importing
(`features/recording/recordingIo.ts`) opens single-source recordings only, asks before it
replaces code the user wrote (not an untouched preset, not the same source), restores
the preset only when the recorded source is still that preset's code, clears the
breakpoints and calls `traceStore.load`. A refused file is reported in the failure
banner (amber, not retryable) and the loaded trace stays as it was. The static demo
([§5.10](#510-static-demo-mode)) reuses `parseRecording`, `importRecording` and
`traceStore.load` unchanged, fetching a bundled `.tracelab.json` instead of reading a file.

### 5.9 C IntelliSense

Completions, signature help and the static hover are computed in the browser from the
editor buffer alone: no backend request, no language server and no added dependency. The
engine under `features/editor/intellisense/` never imports Monaco; `cProviders.ts`,
`useCIntellisense.ts` and `useValueHover.ts` map its results onto Monaco types.

**Data flow.**

```
code ──lexC──▶ tokens ──braceSpans (codeBlocks.ts)──▶ function / block / aggregate spans (unclosed → end of file)
  │                 └──parseDeclaration (declarations.ts)──▶ aggregates, enums, typedefs, functions, variables
  └──scanDirectives (lib/cDirectives.ts)──▶ includes, macros
                         ═▶ SymbolIndex (symbolIndex.ts, memoized by indexFor(file, code))
cursorContext (lib/cCursor.ts) ────┐
memberContextAt (memberAccess.ts) ─┼─▶ completionsAt / signatureHelpAt / staticHoverAt ─▶ cProviders.ts ─▶ Monaco
activeCall (callContext.ts) ───────┘
```

- `indexFor(file, code)` caches one index per file name (`workspace.sourceName`, never a
  fixed name) and rebuilds it on the first request after an edit. Indexing
  `avl_rotations.c` (94 lines) takes a median 0.30 ms in Chromium, so nothing is
  debounced.
- Positions are 1-based `{ line, column }` in UTF-16 code units, as in Monaco and
  `CToken`, so CRLF buffers and non-ASCII text need no conversion.
- The indexer never throws. Unclosed braces, a lone `#define` or `#include <`, 2,000
  nested `(` and 200 nested struct bodies all index in linear time; recursion into nested
  aggregate bodies stops at depth 64.

**Declarations.** The rules are heuristic and tolerate half-typed code:

- Storage classes are dropped from a type's text; qualifiers stay in the text but not in
  its base type. Each declarator owns its stars (`int *a, b` gives `int *` and `int`), a
  function pointer reads as `R (*)(P…)` (an explicit `(void)` list is kept, because it
  differs from `()` before C23), and a pointer to an array as `T (*)[N]`, with base type
  `T`, so `(*rows)[i].field` resolves.
- Inside a function body a declaration is tried at a statement start (the body's first
  token, or after `;`, `{` or `}`) and right after `for (`; at file scope, at every token.
  It starts with a type, qualifier or storage keyword, `struct` / `union` / `enum`, or an
  identifier followed by stars or qualifiers, a name and one of `; , = [ ( :`. `a * b;`
  therefore reads as a declaration, which is harmless.
- `;` always ends a declaration, an unmatched `}` ends it without consuming the brace, and
  the end of the input keeps the declarators parsed so far. `Node *n = malloc(` typed above
  `int z;` keeps `n` and loses `z`, because the unfinished statement runs to that `;`.
- Aggregates are keyed `struct Tag`, or `struct @L:C` (the position of the `{`) when
  anonymous, displayed `struct {…}`. An anonymous member with no declarator is flattened
  into its parent (C11), and nested tagged bodies are registered at file level.
- Scopes come from `braceSpans`, the brace classification that coverage dimming uses. A
  local is visible from the end of its name to the close of its innermost block, a
  parameter inside its function body, a global from its declarator to the end of the file,
  and a `for` header variable until the close of the loop body (or the first `;` at depth 0
  when the body has no braces).
- Typedef chains are followed for up to 16 hops, cycle-safe. Aggregates are looked up in
  the whole file, so a struct used through `typedef struct Node Node;` or a forward
  `struct Node;` above its body still resolves.

**Completions.** `completionsAt` dispatches in this order:

1. A read-only editor, or a caret in a comment, string or char literal: nothing.
2. A directive. After `#`, the ten directives (`#include` inserts `include <>` and reopens
   the list); inside `#include <`, the 16 catalog headers (15 ISO C headers and POSIX
   `<strings.h>`), each adding the `>` unless one follows.
3. After `.` or `->`: the fields of the receiver's type, in declaration order and never
   mixed with other symbols. `memberContextAt` types the receiver by recursive descent
   over names, members, subscripts, `*`, `&` and calls of known functions; a cast resolves
   to nothing.
4. Otherwise, the ranked identifier list, sorted by `sortText = "<tier>-<rank>"`:

| Tier | Contents | Order |
| --- | --- | --- |
| 1 | Visible locals and parameters | Nearest declaration first |
| 2 | Globals, user functions, struct / union / enum tags, typedefs, enum constants, macros | By kind, then declaration order |
| 3 | C library symbols whose header is `#include`d | Alphabetical |
| 4 | C keywords and snippets | Alphabetical, a snippet before its same-named keyword |
| 5 | The other C library symbols, documented "Requires #include <h>" | Alphabetical |

A user symbol hides a library symbol of the same name, in completions, signature help and
hover. Every `detail` is the C type or signature, and a library `detail` starts with its
header (`<stdlib.h> void *malloc(size_t size)`). A library entry's documentation is
Markdown with both the description and the "Requires" note escaped (`markdownText`, as in
signature help and hover), so `<string.h>`, `*` and `_` show literally in the suggest
widget. The library catalog (`libcCatalog.ts`) holds 447 symbols: the ISO C99/C11 contents of
`<stdio.h>`, `<stdlib.h>`, `<string.h>`, `<math.h>`, `<ctype.h>`, `<stdint.h>`,
`<inttypes.h>`, `<limits.h>`, `<float.h>`, `<time.h>`, `<errno.h>`, `<assert.h>`,
`<stdbool.h>`, `<stddef.h>` and `<stdarg.h>`, plus POSIX `<strings.h>` and the POSIX string
and I/O extensions glibc declares by default (`strdup`, `strndup`, `strnlen`, `strtok_r`,
`getline`, `getdelim`, `dprintf`, `asprintf`). Each entry has a prototype (`restrict`
omitted; type-generic math macros take `double`) and a one-line description. Names with a
leading underscore, `gets`, `tmpnam`, `system`, the `float` / `long double` math variants
and wide or multibyte characters are left out. A symbol lists every header that provides
it: `NULL` and `size_t` name five, and every `<stdint.h>` name also lists `<inttypes.h>`,
which includes it, so either include ranks it in tier 3. The entries live in data modules
by header group (`libcDataIo.ts`, `libcDataString.ts`, `libcDataMath.ts`,
`libcDataCore.ts`, `libcDataNumeric.ts`, built with the constructors in `libcEntry.ts`);
the regular families (fixed-width integers, `PRI*` / `SCN*`, `FLT_*` / `DBL_*` / `LDBL_*`)
are generated from tables.

**Signature help.** `activeCall` scans backwards over balanced brackets to the innermost
unclosed call and counts the commas at its top level; literals are not tokens, so the help
stays open inside a string or char argument (`printf("‸")`) and only a comment hides it.
The callee is looked up as a user function (its definition when there is one, else its
prototype), then a function-like macro, then a library function; past the last named
parameter of a variadic function the `...` stays active. Outside function bodies only
macros are looked up, because a `(` there opens the parameter list of a function being
declared (`void insert(int key, ‸`), never a call. The documentation is Markdown built as in
the hover: a macro's `#define` line goes in a C code block, so `((x)*(x)*(x))` keeps its
stars, and a library description is escaped.

**Monaco wiring.**

- `monacoSetup.ts` imports exactly three contributions:
  `editor/contrib/suggest/browser/suggestController` (the suggest widget),
  `features/parameterHints/register` and `features/snippet/register`.
  `features/suggest/register` is not used: it registers inline completions only.
- `useCIntellisense` registers one completion provider (triggers `.`, `>`, `#`, `<`) and
  one signature-help provider (triggers `(` and `,`, retrigger `,`) per editor, answering
  only for that editor's model, and disposes both with it. Each request reads the model's
  text and the editor's `readOnly` option.
- `editorOptions.ts`: quick suggestions in code and strings but never in comments (the
  provider suppresses strings itself, because the C grammar tokenizes `#include <st` as a
  string), word-based suggestions off, parameter hints on and cycling, snippets inline.
- When the editor turns read-only (a run starts), `CodeEditor` closes the suggest widget
  and the parameter hints. The providers also answer nothing while read-only, because
  Monaco's parameter-hints trigger does not check it.
- `Escape` needs no code: Monaco consumes it while a widget is open, and the bit
  inspector, the other `Escape` consumer, exists only in read-only replay.
- `theme.ts` colours the widget, suggest and hover surfaces; parameter hints use the hover
  colours.

**Hover precedence.** `useValueHover` keeps a single hover provider and returns
`pickHover(runtime, () => staticHoverAt(…))`: a runtime value ([§5.7](#57-editor-overlays))
always wins and the static index is consulted only without one, so hover contents never
stack. The static hover resolves members, visible variables, user functions, macros,
typedefs, tags, enum constants and library symbols, in that order, and nothing for
keywords, numbers, comments or strings. Declarations are shown in a C code fence longer
than any backtick run they contain, and prose is Markdown-escaped. A variable that has no
runtime value, such as `a` in `swap` while execution is stopped in `partition`, shows its
declaration (`int *a`, "parameter of swap()"), never a value.

### 5.10 Static demo mode

A build-time flag turns the frontend into a read-only page that GitHub Pages can serve:
no backend, no compiler, and no request beyond its own static files. It replays one
committed recording per preset through the same import path as a user's file.

**Flag and base path.** `vite build --mode demo` (`npm run build:demo`,
`make fe-build-demo`) loads `frontend/.env.demo`: `VITE_DEMO_MODE=true` and
`VITE_BASE_PATH=/TraceLab/`. A shell variable overrides the file, which is how the Pages
workflow passes `configure-pages`' `base_path` (`/<repo>` for a project site, empty for a
user site or custom domain) and `VITE_REPOSITORY_URL`, so a fork deploys under its own
path and links its own Quickstart. `lib/demoMode.ts` exposes `IS_DEMO_MODE` (only the
exact string `"true"`) and `REPOSITORY_URL`. `vite.config.ts` sets Vite's `base` from
`VITE_BASE_PATH` (always ending in `/`, empty meaning `/`) and writes the demo to
`dist-demo/`. Vite then prefixes every emitted URL with the base: the entry script, the
favicon link, Monaco's `new Worker(...)` URL, the codicon font in Monaco's CSS, and
`import.meta.env.BASE_URL`, which the header logo and the recording URLs use. Without it
those requests would go to the domain root and fail under `/TraceLab/`.

**Recordings.** `backend/scripts/generate_demo_recordings.py` (`make demo-recordings`)
runs the real `TraceEngine` in `into` mode over every `frontend/src/presets/c/*.c`
(with a sibling `<stem>.stdin` as input when one exists) and writes
`frontend/public/recordings/<id>.tracelab.json`, where the id is the stem with `-` for
`_`. Frames and the terminal event are the events' wire JSON, exactly what `/ws/trace`
sends, inside the format-v1 envelope of [§5.8](#58-recording-format). A preset that does
not complete keeps its previous file and fails the run; a file without a preset is
deleted. `SOURCE_DATE_EPOCH` (the last commit touching the presets) stamps `created_at`
on a new or changed recording; a recording equal to the previous file apart from
`created_at` keeps that file and its stamp, since the epoch moves with every preset
commit. The traces run under a fixed environment (`PATH` and `LC_ALL=C` only), because GDB
passes its environment to the program and, with ASLR off, the environment's size moves
every stack address. An unchanged preset therefore reproduces byte for byte on the same
machine and checkout; addresses can still differ under another glibc, kernel or `PATH`.
`presets/recordings.test.ts` parses every file with the strict parser and requires its
`sources` to equal the preset's current code, so a preset edited without regenerating
fails CI instead of shipping a replay of other code. It also holds the size budget
(6 MiB per file, 16 MiB raw and 384 KiB gzip in total). The `tracelab:demo-recordings-only`
Vite plugin deletes `recordings/` from every non-demo build after Vite copies `public/`,
and `.dockerignore` keeps the directory out of the image's build context, so the normal
bundle and the runtime image never carry it.

**Loading.** `api/demoRecordings.ts` builds `<base>recordings/<id>.tracelab.json`
(`encodeURIComponent` on the id) and fetches it: a non-OK status, a network `TypeError`
or a `Content-Length` above 64 MiB becomes a `RecordingError`, an abort passes through,
and the body goes through `parseRecording`. `features/demo/demoLoader.ts` owns a small
store (`idle | loading | ready | failed`, plus the preset id) and one sequence per pick:

1. abort the previous download;
2. `traceStore.reset()` and `workspaceStore.loadPreset(id)`, so the source shows at once;
3. `loading`;
4. on success, unless a newer pick superseded this one, `importRecording(recording, () =>
   true)` (the demo editor only ever holds an example, so nothing needs confirming) and
   `ready`;
5. a `RecordingError` that is still current goes to `traceStore.reportImportFailure`
   (the amber banner) and `failed`. An abort, or a refusal that arrives after a newer
   pick, is dropped; any other error is rethrown.

`main.tsx` starts the showcase (`defaultPresetId()` is `showcase-demo` in the demo and
`quicksort` otherwise) before React mounts, outside StrictMode's doubled effects and
regardless of the persisted workspace. Because the trace can then load before Monaco has
its final size, `CodeEditor` reveals the active line again when the editor is laid out
again. It keeps doing so on later layouts (a splitter drag, the I/O drawer) only until the
user takes the view: a wheel, pointer, key or touch event in the editor, or a click-to-jump
from another panel, stops it until the next stop. Monaco moves the scroll position itself
during a layout, so the scroll position cannot tell the two apart.

**Guarded entry points.** Every action that would reach the backend has one choke point:

| Action | Demo behaviour |
| --- | --- |
| Run button, `Ctrl+Enter` on the page and in the editor | `features/controls/runProgram.ts` returns early; the Run slot (`features/demo/DemoRunSlot`) shows a disabled *Run* with a tooltip, or *Load replay* when an example is selected but has no trace (after a failed download), because re-picking the selected example in the dropdown does nothing |
| *Retry* in the failure banner | Hidden: it would reopen a trace socket |
| *Edit source*, typing in the editor | Disabled with a tooltip (`features/editor/ReplayLock`); the editor is read-only with its own message |
| stdin, trace granularity | Read-only textarea and disabled dropdown, each with a tooltip |
| *Memory audit* tab | `DemoAuditNotice` replaces `AuditPanel`, so no audit request can be made |

The header shows a *Static demo* badge linking to the Quickstart, and the status pill
reads `Loading recording…`, then `Replay · N steps`. Stepping, breakpoints, the
visualizers, the inspector, Export and Import are unchanged. All demo copy lives in
`features/demo/demoCopy.ts`.

## 6. Testing strategy

| Layer | Tooling | What it covers |
| --- | --- | --- |
| Backend unit | `pytest -m "not integration"` | Parsers (MI values, `ptype`, declarations, scopes, memory accesses, Valgrind XML and text), heap ledger, address windows, frame inspector and graph semantics with fakes |
| Backend integration | `pytest -m integration`, real gcc, gdb and valgrind | C fixtures traced end to end: the showcase (every visualizer, no warning, clean Memcheck), AVL rotations (speed, NULL guards), Dijkstra, DSU array and node table, DP and `int **` matrices, lists, quicksort, `<math.h>` calls linked against libm, out-parameters, out-of-bounds, leaks, use-after-free, segfault, infinite loop, stdin |
| API | FastAPI `TestClient`, fake engines and auditors, plus real-toolchain API tests | Protocol, close codes, origin policy, body limits, registry, schema export |
| Frontend | Vitest, jsdom, Testing Library | Every pure model, including the C IntelliSense engine over inline C sources; Monaco adapters against a real jsdom editor; stores with fake sockets and timers; components, with demo-mode variants in `*.demo.test.tsx` files that mock `lib/demoMode`; fixtures recorded from real preset traces (`src/test/fixtures/*.json`); the committed demo recordings (strict parse, freshness against each preset, size budget) |
| Contracts | `make contracts-check` | Generated TypeScript matches the Pydantic models |
| Container | `make docker-test`, `make docker-smoke` | Integration tests under the runtime sandbox flags; a booted stack checked for UI assets, a full AVL trace, deterministic addresses, an audit, hardening and leftover processes |

CI ([`.github/workflows/ci.yml`](../.github/workflows/ci.yml)) runs on every push to
`main` and on pull requests. The backend, frontend and Docker jobs start in parallel; the
Docker job (`docker-test`, `docker-smoke`, `docker-save`) runs natively on amd64, plus an
arm64 leg that the matrix adds for public repositories only. It does not wait for the
native jobs: the image build repeats their lint and tests, and a job skipped behind a
failed dependency would hide every matrix leg. The frontend job also builds the static
demo bundle. [`.github/workflows/pages.yml`](../.github/workflows/pages.yml) deploys that
bundle to GitHub Pages on pushes to `main` that touch the frontend (`configure-pages`,
`upload-pages-artifact`, `deploy-pages`; `contents: read` for the build, `pages: write`
and `id-token: write` only for the deploy job; one `pages` concurrency group that never
cancels a deployment in progress).
