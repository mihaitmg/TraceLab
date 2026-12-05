# TraceLab Architecture

This document describes how a C program travels from the editor to the screen: the
backend execution, inspection and Valgrind pipelines, the v4 wire contract between them,
the real-time memory-safety analyzer, and the frontend state, array and graph models.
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
  ENG->>ENG: compile_c (gcc -g3 -O0 -no-pie)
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
a worker thread and returns an `AuditResponse`.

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
   `gcc -g3 -O0 -fno-inline -fno-omit-frame-pointer -no-pie -Wall` in its own process
   group with rlimits and a 5 s timeout. Failure yields a `CompileErrorEvent` whose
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
| `api/` | `contracts.gen.ts` (generated), `contracts.ts` (friendly names, runtime guards), `traceClient.ts`, `auditClient.ts`, `endpoints.ts` |
| `session/` | `traceStore.ts`, `navigation.ts`, `frames.ts`, `auditStore.ts`, `workspaceStore.ts`, `editorStore.ts` |
| `features/editor/` | `CodeEditor` (Monaco, read-only while a trace is loaded, audit and safety markers), `monacoSetup.ts` |
| `features/controls/` | `ExecutionBar`, `Timeline` with a call-depth profile, `shortcuts.ts` |
| `features/inspector/` | Call stack (clickable caller frames) and Locals (diffs, hazard tags) |
| `features/arrays/` | `arrayModel.ts`, `ArrayVisualizer`, `ArrayCard`, `MatrixCard` |
| `features/graph/` | `graphModel.ts`, `topology.ts`, `layouts.ts`, `nodeSvg.ts`, `fieldRows.ts`, `cyStyles.ts`, `cyRenderer.ts`, `useGraphCanvas.ts`, toolbar, legend, pointer badges, node inspector |
| `features/safety/` | `memorySafety.ts`, `MemoryWarningBanner` |
| `features/audit/` | `auditModel.ts`, `AuditPanel` |
| `features/visualizer/`, `features/shell/`, `features/io/` | Tabbed visualizer panel (`suggestTab`), splitter, preset picker, status pill, failure banner, stdin and program output drawer |
| `components/` | `Dropdown` (dark listbox), `ErrorBoundary`, `IconButton`, `useDismiss` |
| `presets/` | Bundled C programs, each traced to completion by the backend before shipping |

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
  WSP[workspaceStore<br/>code, stdin, preset<br/>persisted] --> RUN((run))
  RUN --> TS[traceStore<br/>frames, cursor, status,<br/>completion, failure, playback,<br/>selectedFrame]
  TS --> NAV[navigation.ts<br/>step over/into/out/back]
  TS --> FR[frames.ts<br/>scopes, caller pick]
  TS --> VIEWS[Inspector · Arrays · Graph · Safety banner]
  WSP --> AUD[auditStore<br/>one request, last report + source]
  AUD --> AP[AuditPanel]
  AP --> ED[editorStore<br/>line reveal requests]
  ED --> CE[CodeEditor]
```

- **`traceStore`**: one run at a time. The WebSocket connection lives in the store
  closure, never in React state, so starting or cancelling a run or unmounting a view
  cannot leak a socket. Incoming snapshots are buffered and appended every 40 ms, so a
  2,000-step trace renders smoothly. State: `status` (`idle`, `connecting`, `streaming`,
  `completed`, `failed`, `cancelled`), `frames`, `cursor`, `completion`, `failure`
  (`compile`, `runtime`, `connection` or `schema`), retry notice, `traceMode`,
  auto-play (`playing`, `speedMs` 40–1500, default 350) and `selectedFrame`.
- **`navigation.ts`**: time travel over the recording. The backend records every
  user-visible stop, so *step over* skips frames deeper than the current call depth,
  *step out* runs until the current function has returned, and positions past the last
  received frame clamp to it.
- **`frames.ts`**: the stack frames of one stop. The leaf is `call_stack.at(-1)` with
  `stack_frames.locals`; suspended callers come from `stack_frames.callers`. A selection
  names a caller by depth and function, survives stepping inside the same callee, and
  lapses once that caller is the leaf again or has returned.
- **`workspaceStore`**: the source, stdin and selected preset, persisted to local
  storage (`tracelab.workspace.v1`).
- **`auditStore`**: one Memcheck request at a time; a newer run or a cancel aborts the
  in-flight request. The last report is kept together with the source it was produced
  from, so `isStale` can tell when the editor has moved on.
- **`editorStore`**: reveal-and-flash requests for the editor from other panels; each
  carries a fresh nonce, so jumping to the same line twice flashes it twice.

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
  `NODE_SEP = 48` / `RANK_SEP = 90`. Isolated 0-degree nodes go to
  a grid on the right (`gridLayout`), so convergent edges such as `2 -> 1` in Dijkstra
  never collapse nodes into a ball.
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
  edge, dangling references (live → freed) and links stored in freed blocks.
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

## 6. Testing strategy

| Layer | Tooling | What it covers |
| --- | --- | --- |
| Backend unit | `pytest -m "not integration"` | Parsers (MI values, `ptype`, declarations, scopes, memory accesses, Valgrind XML and text), heap ledger, address windows, frame inspector and graph semantics with fakes |
| Backend integration | `pytest -m integration`, real gcc, gdb and valgrind | C fixtures traced end to end: AVL rotations (speed, NULL guards), Dijkstra, DSU array and node table, DP and `int **` matrices, lists, quicksort, out-parameters, out-of-bounds, leaks, use-after-free, segfault, infinite loop, stdin |
| API | FastAPI `TestClient`, fake engines and auditors, plus real-toolchain API tests | Protocol, close codes, origin policy, body limits, registry, schema export |
| Frontend | Vitest, jsdom, Testing Library | Every pure model; stores with fake sockets and timers; components; fixtures recorded from real preset traces (`src/test/fixtures/*.json`) |
| Contracts | `make contracts-check` | Generated TypeScript matches the Pydantic models |
| Container | `make docker-test`, `make docker-smoke` | Integration tests under the runtime sandbox flags; a booted stack checked for UI assets, a full AVL trace, deterministic addresses, an audit, hardening and leftover processes |

CI ([`.github/workflows/ci.yml`](../.github/workflows/ci.yml)) runs on every push to
`main` and on pull requests. The backend, frontend and Docker jobs start in parallel; the
Docker job (`docker-test`, `docker-smoke`, `docker-save`) runs natively on amd64, plus an
arm64 leg that the matrix adds for public repositories only. It does not wait for the
native jobs: the image build repeats their lint and tests, and a job skipped behind a
failed dependency would hide every matrix leg.
