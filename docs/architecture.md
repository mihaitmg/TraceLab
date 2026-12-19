# TraceLab Architecture

This document describes how a C program travels from the editor to the screen: the
backend execution, inspection and Valgrind pipelines, the in-GDB Python extension,
recording windows, the v6 wire contract between them, the real-time memory-safety
analyzer, live leak detection and heap accounting, the frontend state, array and graph
models, the editor overlays, the recording file format, and the static demo build.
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
   - [3.10 Live leak detection](#310-live-leak-detection)
   - [3.11 Valgrind Memcheck pipeline](#311-valgrind-memcheck-pipeline)
   - [3.12 In-GDB extension](#312-in-gdb-extension)
   - [3.13 Valgrind Callgrind profiler](#313-valgrind-callgrind-profiler)
4. [Wire contract v6](#4-wire-contract-v6)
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
   - [5.11 Analysis report export](#511-analysis-report-export)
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
  topology, layouts, audit, profile, safety) is pure TypeScript with unit tests; React and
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

  UI->>WS: TraceStartRequest (code, stdin, trace_mode, window)
  WS->>REG: claim("trace")
  REG-->>WS: SessionHandle (or ServerBusy, close 1013)
  WS->>ENG: stream_trace (one next() per event)
  ENG->>ENG: compile_c (gcc -g3 -O0 -no-pie target.c -lm)
  ENG->>GDB: source extension, -tracelab-hello, setup, -break-insert -t main, -exec-run
  GDB->>INF: exec via prlimit wrapper
  opt recording window start
    ENG->>GDB: start breakpoint, sentinels, -exec-continue (native)
  end
  loop every user-visible stop
    ENG->>GDB: -tracelab-frames, -tracelab-crawl, batched evaluations
    ENG-->>WS: ExecutionSnapshot (schema v6)
    WS-->>UI: snapshot frame
    ENG->>GDB: -exec-step / -exec-next (+ -exec-finish out of libc)
  end
  opt recording window stop
    ENG->>GDB: -exec-finish up to main's return (native)
  end
  ENG-->>WS: CompletedEvent | ErrorEvent | CompileErrorEvent
  WS-->>UI: terminal event, then close 1000
```

The audit and profile paths are simpler: `POST /api/audit` and `POST /api/profile` each
claim a slot, run one Valgrind process (Memcheck or Callgrind) in a worker thread and
return an `AuditResponse` or a `ProfileResponse`. The static demo build
([§5.10](#510-static-demo-mode)) has none of these paths: it fetches recordings of these streams,
made ahead of time by the same engine, as static files.

## 3. Backend

Python 3.12, FastAPI, uvicorn, Pydantic v2 and `pydantic-settings`. Of `pygdbmi`, only
the MI grammar parser (`pygdbmi.gdbmiparser`) is used, and the in-GDB extension's JSON
replies bypass it ([§3.4](#34-gdbmi-transport)). Tooling: `uv`, `ruff`,
`mypy --strict`, `pytest`.

### 3.1 Package map

| Package | Responsibility | Key modules |
| --- | --- | --- |
| `sandbox/` | Workspaces, compilation, rlimits, process-group teardown, the allocator journal shim (C source and build) | `workspace.py`, `compiler.py`, `output.py`, `limits.py`, `alloc_shim.py`, `shim/alloc_journal.c`, `shim/alloc_journal_spill.c`, `shim/alloc_journal.h` |
| `gdb/` | MI transport, value parsing, session budgets, stepping, frames, the in-GDB extension and its typed client | `mi_transport.py`, `mi_values.py`, `errors.py`, `session.py`, `stepper.py`, `frames.py`, `evaluator.py`, `inferior_tty.py`, `line_table.py`, `extension.py`, `ext/tracelab_gdb.py` |
| `dwarf/` | Type and symbol queries through GDB | `type_resolver.py`, `alignment.py`, `ptype_parser.py`, `array_types.py`, `symbols.py` |
| `analysis/` | Pure syntactic analysis of the C source (no GDB) | `c_source.py`, `c_lexicon.py`, `context.py`, `declarations.py`, `scope_filter.py`, `index_cursors.py`, `matrix_access.py`, `buffer_bounds.py`, `evaluation_guards.py`, `value_origins.py`, `index_forest.py`, `memory_access.py`, `memory_writes.py`, `pointer_usage.py`, `heap_effects.py`, `retention_lines.py` |
| `heap/` | Null guards, address windows, heap ledger and counters, the allocator journal ABI and reader, tcache detection, pure reachability | `address_space.py`, `lifecycle.py`, `accounting.py`, `state_index.py`, `journal.py`, `tcache.py`, `reachability.py` |
| `inspect/` | Snapshot passes over one stop | `context.py`, `classifier.py`, `arrays.py` (`array_reads.py`, `matrix_reads.py`), `pointer_crawler.py` (`crawl_state.py`, `crawl_reads.py`, `struct_reads.py`), `freed_chunks.py`, `heap_buffers.py`, `logical_graph.py`, `graph_semantics.py`, `memory_safety.py`, `allocation_journal.py`, `exactness_gate.py`, `frame_values.py`, `inferior_layout.py`, `leak_evidence.py`, `leak_detector.py`, `leak_exit.py`, `snapshot_builder.py` |
| `valgrind/` | Memcheck and Callgrind runners, shared process handling, parsers and reductions | `process.py`, `runner.py`, `xml_parser.py`, `text_summary.py`, `callgrind.py`, `xtree_memory.py`, `report.py`, `profile.py`, `profile_runner.py` |
| `trace/` | Engine, recording windows, async bridge, session registry | `engine.py`, `window.py`, `runner.py`, `registry.py` |
| `contracts/` | Wire models and JSON Schema export | `snapshot.py`, `protocol.py`, `audit.py`, `profile.py`, `schema.py` |
| `api/` | App factory, routes, guards | `app.py`, `ws_trace.py`, `routes_audit.py`, `routes_profile.py`, `offload.py`, `routes_health.py`, `guards.py`, `services.py` |

### 3.2 API and session lifecycle

| Endpoint | Purpose |
| --- | --- |
| `GET /api/health` | Liveness and capacity (`active_sessions`, `capacity`, `schema_version`); used by the container `HEALTHCHECK` |
| `WS /ws/trace` | One trace session per socket |
| `POST /api/audit` | Valgrind Memcheck audit |
| `POST /api/profile` | Valgrind Callgrind profile, optionally with a simulated cache ([§3.13](#313-valgrind-callgrind-profiler)) |
| `GET /api/openapi.json`, `/api/docs` | OpenAPI document and Swagger UI |
| `/` | The built frontend, when `TRACELAB_STATIC_DIR` is set (the Docker image) |

`create_app()` (`uvicorn tracelab.api.app:create_app --factory`) builds a `Services`
bundle: settings, a `SessionRegistry`, an engine factory, an auditor and a profiler, so
tests can inject fakes. Both on-demand routes go through `api/offload.run_in_slot`, which
claims a registry slot of their kind, runs the blocking job on the registry's worker pool
with the slot's `cancel_event` (keyword-only) and maps a full registry to HTTP 503 with
`Retry-After: 2`. Work enters the pool through `SessionRegistry.submit()`: a shutdown that
closes the pool after the claim, or drops a job still queued, gives the same 503, while a
worker thread that cannot start stays a logged 500 and its job never runs. If the
request's task is cancelled, it sets that event and keeps the slot until the worker has
stopped; a second cancellation stops the wait and releases the slot (the worker pool still
bounds the running jobs), and that `CancelledError` always propagates. A job whose event is already set returns before it compiles. The lifespan hook calls `registry.shutdown()` on exit, which refuses new
sessions, cancels live ones and waits for their worker threads to unwind.

**Trace socket protocol** (`api/ws_trace.py`):

1. The `Origin` header must match `Host` or appear in `TRACELAB_ALLOWED_ORIGINS`;
   otherwise, or when it is not a valid URL, the socket is closed with 1008 before it is
   accepted (HTTP 403 on the wire).
2. The client has `ws_start_timeout_sec` (30 s) to send one `TraceStartRequest`. A
   timeout, a validation error or empty source is answered with an `ErrorEvent`
   (`StartTimeout`, `InvalidRequest`, `EmptySourceError`) and close code 1008 (1009 for a
   message over `max_request_bytes`). A recording window whose start or stop line lies
   past the source (lines counted as `CSourceIndex` counts them) is refused the same way
   (`InvalidWindow`), before a slot is claimed.
3. `registry.claim("trace")` reserves a slot; when all are taken the client receives
   `ErrorEvent(error_type="ServerBusy")` and close code 1013. A server shutdown that
   lands before the trace's first event is answered the same way; a later one ends the
   stream without a terminal event, like any cancelled trace.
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
which kill GDB and the inferior and delete the workspace. Once the pool is shut down (or
the shutdown dropped the queued close), the close runs on a `trace-teardown` thread of
its own; it runs inline on the event loop only when no thread can be started. A close
that outlives its cancelled caller logs a late failure instead of leaving it unretrieved.

**Session registry** (`trace/registry.py`). A capacity-bounded dictionary of
`SessionHandle`s (`kind`, `id`, `cancel_event`) plus a `ThreadPoolExecutor`
with one worker per slot. Traces, audits and profiles share the bound. An HTTP request
releases its slot when its coroutine ends. If its task is cancelled mid-audit or
mid-profile (the client disconnected), `api/offload.run_in_slot` sets the slot's cancel
event and keeps the slot until the worker has stopped Valgrind (one 50 ms poll plus the
0.5 s grace); only a second cancellation, a forced shutdown, stops that wait early. Each
session owns its cancel event and its processes; nothing ever reaches into another
session.

### 3.3 Execution pipeline

`TraceEngine.run(code, stdin, mode, window)` (`trace/engine.py`):

1. **Workspace.** `session_workspace()` creates `<workspace_root>/trace-XXXX` with mode
   0700 and removes it however the block exits.
2. **Compile.** `compile_c(..., instrument=True)` writes `target.c` and runs
   `gcc -g3 -O0 -fno-inline -fno-omit-frame-pointer -no-pie -Wall -o target target.c
   alloc_journal.o -Wl,--wrap=malloc … -lm` in its own process group with rlimits and a
   5 s timeout. The shim object and its `--wrap` flags make the binary *instrumented*
   ([§3.8](#38-heap-lifecycle)); a program that defines an allocator symbol itself
   (`malloc`, `free`, …) is compiled plain, and one that defines an ownership-transfer
   symbol (`strdup`, `getline`, …) only drops that wrap (`vasprintf` drops `asprintf`'s
   too, whose wrapper calls it). The shim refers to those symbols weakly, so the unused
   wrapper still links. A program that defines a `__wrap_*` of its own is compiled plain.
   The engine then creates the presized journal file `alloc.journal` in the workspace. Libraries
   (`Settings.gcc_link_flags`, default `-lm`) come after the source file because the
   linker resolves them left to right; that is what lets `<math.h>` calls on runtime
   values (`sqrt`, `pow`, `atan2`) link. Failure yields a `CompileErrorEvent` whose
   diagnostics are capped at 64 KiB (the start and the end are kept) and have the
   workspace path stripped. The compile polls the session's cancel event every 50 ms: a
   cancelled one stops and reaps gcc and ends the stream silently. Audits and profiles
   pass their cancel event the same way and answer "cancelled".
3. **Session.** `GdbSession` starts
   `gdb --nx --quiet -iex "set auto-load off" --interpreter=mi3 target` through
   `MiTransport`, `source`s the in-GDB extension by absolute path and checks its
   `-tracelab-hello` handshake ([§3.12](#312-in-gdb-extension); a failure is a
   `DebuggerError`), gives the inferior a private pty, and configures GDB in one batch:

   ```text
   -gdb-set confirm off / pagination off / width 0 / height 0
   -gdb-set debuginfod enabled off
   -gdb-set disable-randomization on      # identical addresses on every run
   -gdb-set step-mode off                 # step over functions without line info
   -gdb-set may-call-functions off        # inspecting a stop never runs user code
   -gdb-set print pretty off / address on / symbol off
   -gdb-set print elements <max_array_elements> / repeats unlimited
   -inferior-tty-set <pty>
   -gdb-set exec-wrapper prlimit --core=0 --as=… --cpu=… --fsize=… --nproc=… --
   -gdb-set environment TRACELAB_ALLOC_JOURNAL=<workdir>/alloc.journal
   -exec-arguments < stdin.txt            # or /dev/null: a read never blocks
   -tracelab-journal-arm {…}              # the journal's lap spill (§3.8)
   -break-insert -t main
   -exec-run
   ```

   An `^error` to `exec-wrapper`, `-exec-arguments`, `disable-randomization`, the pty,
   the environment, `may-call-functions` or the breakpoint aborts the session with a
   `DebuggerError` that names only the setting (`-gdb-set exec-wrapper failed`, or
   `GDB Python extension unavailable` for the extension load). Neither the command's value
   nor GDB's reply reaches the client, as either may name a workspace path or the pty;
   the reply is logged on the server. The display settings only tune GDB's output and
   are not checked.

   **Recording window** (`trace/window.py`, optional). With a `window.start`, the
   program stopped at `main` is armed with a temporary breakpoint on the start line
   whose ignore count skips its first `hit - 1` hits, never-stopping *sentinel*
   breakpoints on every line that may hand memory to a library
   (`analysis/retention_lines.py`), and run natively with `-exec-continue`
   (`GdbSession.continue_until`: bounded by the session wall clock and cancellation
   only, not the per-step timeout). At the opening stop the sentinels' hit counts are
   read and deleted, the journal is replayed as step 0, and recording continues as
   below ([§3.10](#310-live-leak-detection) covers the leak rules). A `window.stop` is a
   never-stopping counter breakpoint armed at `main`; at the recorded stop on its line
   once its `hit`-th hit ran (both bounds count GDB breakpoint hits since the program
   started; a loop header is hit once, on entering the loop), recording ends and the
   *tail* runs natively: frames are finished, library frames included, until the
   program stops in `main` as the outermost frame, then `main` is finished. The start
   line never reached ends the run with zero snapshots and
   `CompletedEvent.window.start_reached == false`, and so does a program that dies before
   `main` (in a constructor) under a window with only a stop bound.

4. **Step loop.** For every user-visible stop (the first one inside the window, if any):
   `FrameInspector.collect()` → `SnapshotBuilder.build()` (which first replays the
   journal records committed since the previous stop) → yield the snapshot →
   `record_pending_accesses()` → `Stepper.step()`. `record_pending_accesses()` runs while
   the program is still stopped *before* the line executes, so memory accesses are judged
   against the state they will see. A `free()` is replayed at the stop right after its
   line ran, so the block is drawn `[FREED]` on that step. After each step, GDB's
   `=thread-created` notification hides roots ([§3.10](#310-live-leak-detection)) for a
   thread no stepped line showed.
5. **Completion.** When the stepper reports termination (or `main` returned into libc),
   `run_to_exit()` deletes breakpoints and continues so final output is flushed; the
   engine yields `CompletedEvent(total_steps, exit_code, signal, stdout_delta,
   heap_exit, window)`. When `main` returned normally (stepped, or finished by a
   window's tail), the process is still alive in the C runtime, so the leak detector
   builds the exit heap report ([§3.10](#310-live-leak-detection)) *before*
   `run_to_exit()`; after a tail it reads every live block afresh.
   `TraceAbort` subclasses become `ErrorEvent`s (`TimeoutError`, `StepLimitExceeded`,
   `DebuggerError`); cancellation ends the stream silently. The boundary is the whole
   `run()` generator, workspace creation, compile, stdin and journal included, and the
   event is sent after the session and the workspace are gone. Any other exception is
   logged with its traceback and sent as `InternalTracerError` with only its class name
   (`Internal tracer error (OSError).`): its text may name sandbox paths.

**Budgets** (all `TRACELAB_*` overridable):

| Budget | Default | Enforced by |
| --- | --- | --- |
| Recorded stops | 5,000 | `Stepper` (`StepLimitExceeded`) |
| Session wall clock | 60 s | `GdbSession.check_budget` on every transport tick; the only clock on a window's fast-forward and tail, whose timeout names the window |
| One step | 3 s of inactivity | `GdbSession.execute` (an infinite loop on one line) |
| Pipe poll tick | 1.5 ms | `MiTransport` guard callback |
| Frames per stop | 12,000 | `-tracelab-frames` (`TRACELAB_MAX_STACK_FRAMES`); deeper is a `DebuggerError` |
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
  only. Expressions that would dereference a pointer cast of the NULL address
  (`*(struct Node *) 0x0`, `*(int[3]*)(0x0)`, `((T * const)0x0UL)->next`,
  `*(int (*)[3]) 0X0`) are never sent, and neither is a bare one. A comparison is:
  `p != 0x0`, and `(p != (void *)0x0) != 0` too (`dereferences_null_cast`). Neither is a
  source expression with a side effect (`tab[i++]`, `a[i <<= 1]`, any call;
  `c_lexicon.is_side_effect_free`): it has no value, and a value made through a pointer
  counts as computed, so its block is pinned.
- **JSON fast path.** Every in-GDB extension command replies
  `<token>^done,json="<c-string>"`. Such a record skips pygdbmi: one regex unescapes
  GDB's c-string quoting (the extension emits ASCII-only JSON) and `json.loads` decodes
  it into `MiResult.json`, about 10 times faster than the MI grammar parser on the same
  record. A record that does not decode is a `GdbProcessError`, latched for the session.
- The loop wakes every `poll_sec` (1.5 ms) only to run the guard callback (cancellation,
  deadlines); data is consumed as soon as it arrives. A write that finds GDB's stdin
  pipe full drains stdout meanwhile and runs the same guard, bounded by the command's
  timeout, so a GDB that stops reading cannot block cancellation.
- Only each new read is searched for a line break, and a line is copied out once when it
  completes, so a reply of megabytes on one line (a spill page) costs linear time.
- The inferior's pty is registered as an extra reader, so program output is drained
  continuously and never glues itself onto an MI record. libc line-buffers a tty, so
  output appears step by step. Past the 1 MiB budget the rest is read and dropped, and
  `[output truncated]` follows the last byte kept (a character the cut splits becomes
  U+FFFD); the final read flushes an incomplete trailing character the same way.
- A session that fails while it is being built closes its pty and selector itself, and
  the engine enters it before wiring the inspectors, so no descriptor outlives a trace.
- `close()` exits GDB, kills its process group and the inferior's group (GDB starts the
  inferior in a session of its own), reaps GDB and closes the pipes. An inferior that GDB
  did not reap before dying is reparented to PID 1 (`tini` in the container), which
  reaps it.

### 3.5 Stepping and library blacklisting

`gdb/stepper.py`:

- **`into`** (default): `-exec-step` on lines that call a non-libc function, or call
  through a pointer that may hold one (`(*hook)(n)`, `table[i](n)`, `ops->free(p)`,
  `pick()(n)`; `CSourceIndex.has_user_call`), `-exec-next` otherwise. A pointer that holds
  a library function is stepped over by GDB, or left as foreign code (below).
- **`over`**: always `-exec-next`; every call is one step.
- Any stop outside the user's source file, in a path under `/usr/include/`, `/usr/lib/`,
  `/usr/src/`, `/lib/` or `/build/`, or without line information, is *foreign* and is
  left with `-exec-finish`. When that lands back in the middle of the line it started
  from, the original step command is re-issued, so the rest of the line, including a
  second user call on it, still runs. At most 64 hops per step; past 32 the rest of the
  line is stepped over with `-exec-next`, so a one-line loop calling library code with
  debug info through a pointer never ends the trace.
- **Returns in `into` mode.** GDB finishes a line with the stepping mode of the frame
  that started the command, so a plain step out of a callee that returned mid-line would
  step *over* every later user call on that line (`use(make())` would never enter
  `use`). Stepping off a function's closing brace therefore runs `-exec-finish` to the
  caller and re-issues the step from the caller's line. The value `-exec-finish` reports
  is kept as `Stepper.transit` while it is still in flight at the caller's closing brace
  (`return f(x);`), because it then lives only in the return register; the leak detector
  treats it as a root. A one-line function whose line holds a user call
  (`{ return make(x); }`) is finished as well; a further user call that line runs is not
  stopped in, but the allocator journal still records every allocation and free it
  makes. Values a callee returns mid-line into a pending call are kept as
  `Stepper.returned` while the stop is deeper than that call. No stop is ever reported
  mid-line.
- `returned_from_main` is set when a step from `main` reaches the C runtime frame it
  returns to (named, or unnamed without a line on a stripped libc; never a
  `signal-received` stop). An unnamed frame counts only when the step command itself
  stopped there: a `-exec-finish` out of a library frame lands in that frame's caller,
  which may be a stripped library `main` called and is still running in.
- Reaching the libc entry frames (`__libc_start_call_main`, `__libc_start_main`, `exit`,
  …) means `main` has returned.

`libc6-dbg` is installed in the image so glibc frames carry file names and are recognised
as foreign rather than mistaken for user code.

### 3.6 Frames and scope-aware locals

**Frames** (`gdb/frames.py`). One `-tracelab-frames` command per stop reads every user
frame's variables in place, in `-stack-list-variables --simple-values` shape, through
`Frame.read_var` without ever selecting a frame, so frame 0 stays selected for the next
`-exec-*` command. A user frame is any named frame of the source file, whatever its name
(`_helper` included), so the call stack and its depth match the frames the stepper stops
in. A suspended caller's values are therefore always current, whatever
wrote them (a callee writing through an alias no syntax shows). Which of a caller's
variables are *visible* is decided while that caller is the leaf and kept while it is
suspended, since its line does not move and a declaration it is still executing must
stay hidden. A caller pointer shadowed by a leaf variable of the same name is kept as
`fn#depth:var` so the pointer graph still sees the reference.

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
arrays, compound literals (`p = (struct P){ .x = 1 }`) and `for` init clauses, over the
source with preprocessor directives blanked. A name one block declares twice sits in
`#if` / `#else` branches, so the DWARF declaration line decides. Executed lines are tracked per *activation*:
`ScopeFilter.sync_call_stack()` starts a fresh set whenever a frame is new, so recursion
does not leak visibility between calls. Variables the parser cannot attribute (macro
expansions) fall back to DWARF declaration lines read through the extension's
`-tracelab-symbols` (`dwarf/symbols.py`). Activations entered before a recording window
opened have no executed-line history: `assume_executed_before` treats every line before
their current one as executed, which can only show an extra variable (and so keep a
block reachable), never hide one.

### 3.7 Inspection passes

`SnapshotBuilder.build()` (`inspect/snapshot_builder.py`) runs the passes in order. Passes
1–7 are each wrapped in a guard: an exception drops only that pass's output, while
`TraceAbort` (cancel, timeout, dead debugger) always propagates. Pass 0
(`allocations.apply`) is deliberately unguarded: a failed replay would leave the ledger
silently behind the heap.

| Pass | Module | Output |
| --- | --- | --- |
| 0. Journal replay | `allocation_journal.py`, `exactness_gate.py` | Allocations (exact size and site line), frees and reallocs journaled since the previous stop, replayed into the heap ledger; blocks a library may retain pinned ([§3.8](#38-heap-lifecycle), [§3.10](#310-live-leak-detection)) |
| 1. Classify | `classifier.py` | Scope-filtered locals sorted by type shape; pointers null-guarded; stack addresses of fixed arrays and structs resolved in one batch; caller locals |
| 2. Arrays | `arrays.py` (`array_reads.py`, `matrix_reads.py`, `heap_buffers.py`) | 1D arrays, heap buffers sized by the ledger, compound (struct) arrays, fixed `T[R][C]` matrices, `T **` row-pointer matrices, struct pointer tables; each with `active_indices`, `access` and `frame_depth` |
| 3. Pointer crawl | `pointer_crawler.py` | BFS over the struct graph; one `-tracelab-crawl` prefetches the struct closure of the roots (typed fields, bounded by `max_nodes`) and a miss costs one more; tables and buffers stay on batched `evaluate_many`; freed blocks replayed from the ledger, never dereferenced (a struct's freed buffer included); buffers owned by structs (`s->data`) |
| 4. Leak pass | `leak_detector.py` | `leak` warnings, `heap: HeapStats` and the leaked cards ([§3.10](#310-live-leak-detection)) |
| 5. Logical projection | `logical_graph.py`, `graph_semantics.py` | `G = (V, E)` from vertex tables, adjacency lists or index forests; variable roles (vertex, metric, traversal pointer) |
| 6. Value origins | `value_origins.py` | `x = arr[expr]` loads resolved to a slot |
| 7. Memory safety | `memory_safety.py` | `memory_warnings` and per-local `hazards` |

**DWARF type resolution** (`dwarf/type_resolver.py`). Each distinct type spelling costs
at most one `ptype` round trip per session. Judging a pointer's alignment adds one
`ptype /o` per struct, asked only when a first member looks like an encoded link.
`ptype_parser.py` extracts the canonical `struct Tag`, trailing pointer stars and ordered field declarations without interpreting
field names. The resolver answers "is this a struct with links to structs", "is this
field a pointer" and builds canonical dereference casts (`*((struct Node *)0x4052a0)`).
Members of an untagged type keep its body in their declared type
(`union { int a; float b; }`), so leak checks judge what they really hold. An unnamed
member is shown as one opaque field, `<anonymous 1>`, `<anonymous 2>` and so on
(`mi_values.member_keys`); it is never flattened into its parent. Levels GDB folds to
`{...}` are assumed to hide a pointer. A pointer member that aims at rows
(`int (*mat)[4]`), at code or at an untagged struct names no type the crawl could read
its target by: the address is kept as a word for the leak pass, and no card is drawn.
The crawl follows a pointer member only to a struct or union
(`TypeResolver.pointee_aggregate`, which strips exactly one `*`, or two for a table):
`void *`, `enum E *`, `int **` and `struct Node ***` members stay words of their owner,
so the crawl never types their blocks (a `struct Node ***` used to draw its
`struct Node **` table as a node). glibc's runtime unions (`pthread_mutex_t *`,
`union pthread_attr *`) are no user card either, and a qualified union typedef
(`typedef const union U ConstU;`) is still a union. In the extension, a zero-size block
that cannot be read is one unreadable block: the rest of the crawl goes on.
`ptype` prints the struct body for every typedef built on a struct, so only the text after
the body says what the typedef is: nothing, `*` or `**`. An array
(`typedef struct Node Pair[2]`), a function pointer (`typedef struct Node *(*Maker)(int)`)
or a `***` is never read as the struct, whether named by a typedef or spelled out. A member declared with such an array typedef is
drawn like the array it names; a local is not drawn, and since no source shows its
elements, leak checks stay `inconclusive` while it is in scope.

**Address windows** (`heap/address_space.py`). With `-no-pie` and ASLR disabled, text and
data start at `0x400000` and the kernel maps the main stack just below the top of the
user address space. That top is read once from the `[stack]` line of
`/proc/self/maps` and rounded up to a power of two (2^47 on x86-64; 2^48 or 2^39 on
arm64), so the heap/data, buffer and library windows are measured rather than tied to the
x86-64 `0x7f…` range.

**Syntactic analyzers** (`analysis/`, pure Python over a comment- and literal-free view of
the source). `CSourceIndex` numbers lines as gcc does: `\n`, `\r\n` and a lone `\r` each end
a line and are indexed as `\n`, while a form feed or a Unicode separator ends none:

- `index_cursors.py`: a scalar becomes an index badge only when the source proves it
  subscripts that array: it appears inside a subscript chain or a `*(p + i)` offset,
  drives a `for` loop over a function that touches the array, or is assigned from or
  into such a variable (two propagation passes).
- `matrix_access.py`: which `m[row][col]` the current line (or function) touches. For a
  caller's matrix, the expressions are evaluated in frame 0 after `bind_to_scalars`
  substitutes that caller's integer locals; any other identifier makes the access
  unevaluable rather than resolved in the wrong frame.
- `buffer_bounds.py`: the element count of a `T *` heap buffer when the heap ledger
  cannot prove it (see `inspect/heap_buffers.py` below). It comes from the identifiers
  in the allocation size, `< n` / `n - 1` loop bounds, sibling struct fields or frame
  locals. `allocation_size_identifiers` reads every argument of `malloc` / `calloc` /
  `realloc` (not `realloc`'s old pointer) and drops `sizeof` terms, matching nested
  parentheses (`sizeof(((struct S *)0)->f)`), so
  `sizeof(int) * n`, `sizeof *v * n` and `n * sizeof(int)` all name `n`. These lengths
  are *inferred*. *Proven* byte extents come only from the allocator journal, which
  records each block's exact requested size (`HeapLedger.record_allocation`,
  [§3.8](#38-heap-lifecycle)).
- `inspect/heap_buffers.py` (`HeapBufferSizer`): the length of a `T *` buffer that
  points into a tracked block is `(size - offset) // sizeof(T)`, where
  `HeapLedger.extent` returns the block holding the address (its start or an interior
  byte, a live block winning over released ones). Addresses outside the range of every
  tracked block (stack and global arrays passed as `T *`) return in O(1), without
  scanning the ledger; an interior pointer into a live (allocated or leaked) block is
  found in O(live) through the ledger's state indexes, and only an address no live block
  holds falls back to the full scan over released (freed and purged) blocks. A live block allocated out of the journal's sight (no proven
  size) at or before the address, inside a freed block, makes the extent unknown rather
  than released. `sizeof(T)` is measured in the
  inferior once per type and session. This covers literal sizes, macros, `calloc`,
  growing and shrinking `realloc`, and interior pointers (`v + 2`). A released block,
  or one smaller than one element (`malloc(3)` for `int *`), proves the pointer empty:
  no array is drawn and no fallback runs. Untracked blocks, an inexact ledger and
  unknown element sizes fall back to `buffer_bounds.py`. Two more cases are left to that
  fallback. A character pointer the program never subscripts (a `strdup` string) is one.
  A pointer into a block the crawler typed as a struct (`&s->hits`, `bag->items`) is the
  other: it reaches one member, never an array running to the end of the struct. Only a
  block reached through a struct or union pointer is typed that way, so a block behind a
  `void *` or `enum E *` member keeps its length. `void *` and struct pointers are never
  buffers (struct nodes stay in the pointer graph). The arrays pass uses the sizer for
  heap buffers and for the slots of `S **` tables and the rows and columns of `T **`
  matrices (`malloc(3 * sizeof(int *))`, `calloc(SIZE, sizeof(struct Node *))`), and so
  do the crawler's `int *` struct fields. Each row of a jagged `T **` matrix is read to
  its own proven length (the first row's only where the ledger proves nothing), so a short
  row is never over-read into the next block, and the matrix is as wide as its widest
  row. Rows proven shorter than one element draw no matrix, and a released table or
  matrix is never read, even with a length remembered while it was live. A table or
  matrix over its cap (`max_struct_buffer_elements`, `max_matrix_dim`) is still skipped,
  not clamped: a linked table's slots register a container, whose capacity would be
  wrong, and the crawler marks such a member incomplete the same way. Struct buffers and tables reached through a
  struct member (`StructArrayReader`, `s->table`) keep the syntactic inference.
  Out-of-bounds verdicts still read only `proven_size` at block starts.
- `index_forest.py`: an `int` buffer encodes a forest when syntax proves self-indexing
  (`p[p[x]]`, `p[i] = i`, `x != p[x]`).
- `value_origins.py`: `x = arr[expr]` is confirmed by re-evaluating the subscript, or by
  the slot being the *unique* element equal to the value (it may have moved in a swap).
  The loads come from the leaf function's body, so the snapshot builder checks them only
  against the leaf frame's arrays: a caller's array of the same name never stands in.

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
  │   ▲                          ▲                                            │
  │   └── allocator returns the same address on the line just executed ◀─────┘
  │                              │
  └─last reference dropped─▶ LEAKED ──free() observed (verdict was wrong)
```

- A journaled `free` makes the block `FREED` at the stop right after its line ran. When
  the line's `free(expr)` calls (`CSourceIndex.free_exprs`) pair one-to-one with the
  journaled frees, the block remembers the expression (`freed_by`).
- A `FREED` block stays drawn on its free step, and on every later step while any
  pointer still references it (`[FREED · DANGLING]`). Its last observed fields and edges
  are replayed; the backend never dereferences it again. Once nothing references it, it
  is `PURGED`: not drawn, and shown from the ledger again if a stale pointer turns up
  (the in-GDB crawl may read its bytes, which the backend discards).
- The ledger never forgets an address, so per-step queries (`tracked_live`,
  `untracked_live`, `leaked_blocks`, `freed_blocks`, `freed_on`, `retained_orphans`,
  `purge_unreferenced`, the counts in `stats`) read per-state indexes
  (`heap/state_index.py`) instead of every block: a step costs O(active blocks), not
  O(blocks ever seen). Blocks enter, leave or change state only through
  `HeapLedger._put` / `_move`, which keep the indexes in step. Each index yields blocks
  in the ledger's first-sight order (the crawl frontier and the leak cards depend on
  it), re-sorting lazily after an allocator hands back an old address.
- `heap/tcache.py` detects glibc tcache metadata (a safe-linked next pointer
  `(chunk >> 12) ^ next` in the first word, the per-process key in the second) in a block
  previously observed clean. That marks a block released out of the journal's sight
  (`freed_via: "tcache"`), a backstop that turns the ledger inexact.
  A number in the first member is only a suspect, since a counter passes through the page
  number the link of an empty bin holds (1029 for page `0x405`); a member whose value
  needs more than 32 bits must equal the page exactly. `inspect/freed_chunks.py`
  then reads the first 16 bytes: they must be a whole 64-bit link followed by a word past
  the user address space (the key), and the members stored in that second word must have
  changed since the block was last crawled live.
  The allocation journal settles the rest: its shim learns the process's own tcache key at
  attach (journal ABI v3, `HeapLedger.tcache_key`). With the key known, every match is
  confirmed on the raw head, and its second word must equal that key exactly. A live
  `struct { long count; double total; }` holding `{page, -1.5}` (or `{page, -1L}`) passes
  every other check, since a negative word also lies past the user address space, but it
  never holds the key (TL-005, `tcache_lookalike.c`). Without the key (a glibc without
  one, the tcache turned off), a block the exact journal tracks is never judged by its
  members; only untracked blocks, or any block once the ledger is inexact, still are.
  A live pointer is never taken for metadata: a "pointer" counts as the key only past the
  user address space, and a first member that is a possible address, aligned for the type
  it points at (`dwarf/alignment.py`), is no encoded link. A struct counts as aligned like
  its widest member only when the offsets and size in `ptype /o` agree, so one that
  packing moved never looks misaligned. A freed block whose encoded link happens to be aligned is missed
  instead.
- When an allocator hands a released address out again, `record_allocation` replaces the
  old entry with a fresh lifecycle, so the new owner is not reported as dangling.
- Allocated blocks no longer reached from any root are kept on the canvas for
  `orphan_retention_steps` (3) stops, because function epilogues briefly drop the only
  reference; whether such a block is lost is decided by the leak pass, not by the
  crawler.
- `LEAKED` is terminal. The one way out is an observed `free()` of a leaked block, which
  proves the verdict wrong: the block becomes `FREED`, its bytes leave `leaked_bytes`
  and a `logger.warning` records the event.

**Allocator journal** (`sandbox/shim/alloc_journal.c`, `heap/journal.py`,
`inspect/allocation_journal.py`). Trace binaries are linked with a small C object through
`-Wl,--wrap=<sym>` for `malloc`, `calloc`, `realloc`, `reallocarray`, `free`,
`aligned_alloc`, `posix_memalign` and the ownership-transfer calls `strdup`, `strndup`,
`getline`, `getdelim`, `asprintf`, `vasprintf` and `realpath`. The linker redirects only
references from the user's object file, so every call the user's code makes (including
`&free` handed to `tdestroy`) goes through a wrapper, while libc's own allocations
(stdio buffers, locale data) never do. Each wrapper calls the real function and appends
one 40-byte record (kind, result, old pointer, requested size, return address) to a
`MAP_SHARED` file the backend presized; a process-wide spinlock keeps cross-thread
address reuse in causal order, and `free` is recorded before the real call. The sizes
are exact by contract: the requested size, `nmemb * size`, `strlen(result) + 1` for
`strdup` / `strndup` / `realpath`, the return value + 1 for `asprintf`, and the new `*n`
for `getline`. glibc chunk headers are never read.

At each stop (GDB runs all-stop, so every thread is halted) `AllocationJournal.apply()`
reads the records committed since the previous stop with `pread` on a descriptor
the backend opened before the program ran (never a mapping, never reopened by path: the
program can shrink or replace the file, [security.md §5](security.md#5-process-isolation-with-prlimit)),
with **zero** MI commands, and replays them into the ledger:

- an allocation records a *tracked* block with its exact size and an `AllocationSite`
  whose line is the line-table entry of the wrapper's return address
  (`gdb/line_table.py`, one lazy `-symbol-list-lines` per session; addresses are masked
  to 48 bits for arm64 pointer authentication). A caller outside the user's text (libc
  running a user callback) gives line 0, shown as an unknown line;
- `free` releases the block; `realloc`, `reallocarray` and `getline` growth count as one
  free plus one allocation, as Memcheck counts them (`freed_via: "realloc"`), even when
  the block did not move; a failed call changes nothing;
- blocks allocated by a function's last line (`return calloc(n, size);`) are listed as
  `returning`, held only by the return register on the closing-brace stop, and rooted for
  that stop;
- a record reserved but not yet committed (a wrapper in flight, or a thread halted
  mid-write) is read at the next stop; while a wrapper is in flight the ledger is
  `lagging` and that one stop is `inconclusive`. A signal handler that allocates while it
  interrupts a wrapper is not journaled (`reentrant call`, ledger inexact); the wrapper's
  own count is settled before it stops treating calls as nested, so it never stays behind.

**Lap spill (journal ABI v2).** The file holds `alloc_journal_capacity` records (one
*lap*). Once a commit fills three quarters of it, the shim calls the no-inline hook
`__tracelab_journal_spill(hdr)`, compiled with debug info in its own translation unit so
GDB can read its argument. The extension's breakpoint on that hook never stops the
program (`stop()` returns `False`): when every reserved slot is committed, it copies the
record region out with `Inferior.read_memory`, keeps the bytes in GDB, zeroes the
records and `reserved` with `write_memory` and increments the header's `laps` word
(offset 52). The reader notices a changed `laps` and fetches the spilled laps with
`-tracelab-journal-spill`, which hands each lap out once and drops it from GDB (base64, paged at 4 MiB of records and at least one lap, so a
reply stays well inside the per-command timeout at any capacity; at the default capacity
a page is one 2.5 MiB lap), then validates them exactly like file records; the extension never parses a record. GDB holds at most
`alloc_journal_spill_max_records` (4 Mi records, 160 MiB) unfetched (laps already
fetched no longer count); past that it ORs `LOST_OVERFLOW` into the header's `lost`
word (offset 32) and the ledger is inexact for the rest of the run. A window's
fast-forward over 400,000 allocator events (200,000 allocations and as many frees) therefore keeps the ledger exact, and normal
stepping no longer overflows either.

**Tcache key (journal ABI v3).** glibc (>= 2.34) writes one random per-process word into
the second word of every chunk it puts on a tcache bin. Before the journal goes live, the
shim's constructor allocates a 16-byte chunk, clears its second word, frees it, and stores
whatever glibc wrote there in the header's `tcache_key` word (offset 56, formerly zero;
0 means unknown). It then allocates the chunk again and keeps it. glibc >= 2.42 sets the
tcache up only at the first free, so a chunk left in its bin would sit in front of the
tcache struct and the program's first blocks could no longer grow in place against the
top chunk. Last, it clears 4 KiB of stack below its frame, where the allocator calls left
the key, so uninitialised locals in the program stay the same from run to run. That
function is built `noinline, noipa, no_stack_protector`: under the distro default
`-fstack-protector-strong` it would store the process's random canary in the very frame
it clears. The probe goes through `__real_*` and is never journaled. The reader latches
the key on the first attached read that holds one; a later change is a stray store into
the header and marks the journal corrupt. `JournalBatch.tcache_key` carries the key to
`AllocationJournal`, which sets `HeapLedger.tcache_key` once, from an attached batch that
is not corrupt. The lazily built shim object is cached under a digest of its sources,
its compiler flags and the machine.

Out-of-bounds checks read proven sizes from the ledger (`proven_size`, `None` while the
ledger is inexact), so there is one store of sizes. A block the crawler reaches that no
record created (allocated by an unwrapped call such as `scandir` or `open_memstream`) is
*untracked*: drawn, never counted in bytes and never judged.

`stats(leak_check)` builds the `HeapStats` sent on every snapshot: live bytes and blocks
(leaked blocks are still allocated memory, so they count there and in `leaked_bytes`),
totals of allocations and frees, the peak (measured at stop granularity, so a peak
during a window's fast-forward is not seen) and `untracked_blocks`, the number of drawn
blocks missing from every byte counter. `lost_before_window_bytes` / `_blocks` count the
leaked blocks whose loss happened before a recording window opened (included in
`leaked_*`).

**Exactness.** `HeapLedger.exact` means "the journal is attached and nothing was lost".
It turns `False` for the rest of the session, keeping the first reason, and every later
step reports `leak_check: "untracked"`, when:

| Cause | Detected by |
| --- | --- |
| No shim object, a plain compile (the program defines an allocator symbol), or a journal never attached | `AllocationJournal.apply` |
| The journal lost events: overflow (a lap that could not be spilled, or more than `TRACELAB_ALLOC_JOURNAL_SPILL_MAX_RECORDS` unfetched), a re-entrant call from a signal handler, an allocation before the shim attached (a user constructor) | header `lost` bits |
| A corrupt header or record, or a record still uncommitted at the exit report | `JournalReader`, `AllocationJournal` |
| A tracked block handed by address to `argz_*` / `envz_*`, which reallocate it inside libc | `ExactnessGate` (`released_through_address`) |
| A tracked block carries tcache metadata (freed out of sight) | `pointer_crawler.py` |
| An allocator returns an address the ledger holds as a live tracked block (a missed free) | `HeapLedger.record_allocation` |

Every M14 line-level gate (`over` mode, calls through expressions, unrecognised `free`
arguments, uncaptured `realloc`, allocator calls in a one-line loop, freeing callbacks,
`getline(&line, …)`, one-line functions with two calls) is gone: the journal sees those
calls wherever they run. What remains uncertain is *reachability*, handled by hidden
roots and pinning ([§3.10](#310-live-leak-detection)).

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

- the plain variables the line assigns (a later write clears a taint).

A chained store writes every left-hand side and reads only the value on the right, into
every plain target: `a = *p = 5;` is one write of `*p`, never a load of it, so `a` is not
tainted. An assignment in the middle operand of a conditional (`ok ? x = a[99] : 0;`) is
read under the condition in front of it. An access through a pointer an earlier
statement of the same line assigns (`p = malloc(sizeof *p); p->id = 1;`,
`q->buf = malloc(n); q->buf[3] = 0;`) is marked `rebound`: the stop before the line still
sees the old value, so the monitor never judges it. A read before the write (`p = p->next`)
is still judged, and so are the clauses of a `for` header, which run in their own order.
A written member path counts too (`s.p = q; s.p->id = 1;`, `s.p++`, `init(&q->buf)`),
and so does each earlier declarator of one declaration (`int *p = malloc(n), v = p[5];`).
A top-level comma expression is one assignment per operand, run in order:
`a = 1, b = c[9];` reads `c[9]` into `b` only, and `p = malloc(sizeof *p), p->id = 1;`
marks `p->id` rebound. A comma inside brackets or in a conditional's middle operand is not
one of them.

`sizeof` operands are never evaluated and `&p->f` / `&a[i]` only compute addresses, so
neither counts as an access. `n * p[i]` declares `p` only where a declaration may stand,
never after `return` or in a condition, and `int (*ft[2])(int) = …` declares `ft`: the
numbers in a declarator are dimensions, not subscripts. Shapes it cannot follow (casts of expressions, calls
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
  B->>G: step over L
  Note over B: stop N+1
  B->>B: replay the allocator journal (allocations, frees of L)
  B->>M: observe(): warnings of L, taints, dangling locals
  M-->>B: memory warnings and local hazards
```

- **Use-after-free**: the base pointer addresses a block the ledger holds as released
  (an observed `free()`, or tcache metadata).
- **Out-of-bounds**: a subscript outside `[0, length)` where the length is *proven*:
  DWARF dimensions of stack, global or struct-member arrays and matrix rows (through
  `->` / `.` paths typed by the `TypeResolver`), or the exact requested size the
  allocator journal recorded for the block. Inferred buffer lengths, and sizes while the
  ledger is inexact, never produce a verdict. A pointer to array (`int (*m)[4]`, also how
  a parameter `int m[][4]` is declared) proves the column count of `m[i][j]` only: its
  rows are bounded by the block it points to, if any (`dwarf/array_types.py`). A
  block smaller than one element (`int *a = malloc(3)`) holds none, so `a[0]` is reported
  when the element is a scalar; a struct's first members may still fit, and an array
  declared with length 0 (the GNU trailing array) proves nothing. A subscript whose index the line itself
  assigns (`for (int i = 0; …) a[i]`) is not judged; `a[i++]` still is.
- **Guarded accesses** (`analysis/evaluation_guards.py`): a stop proves that its line
  starts to run, not that all of it does. An access after `&&`, `||` or `?`, or in the body
  of an `if`, `else`, `while` or `for` on the same line, carries the conditions it depends
  on, read from the whole statement when that spans several lines. Only when such an
  access would be reported are they evaluated, and it is reported only if they prove that
  it runs (`i <= 4 && a[i]` with `i == 4` is, `i < 4 && a[i]` is not). A condition with a
  side effect, a read through a pointer, or a name the line assigns proves nothing, and
  neither does a line where a branch may have left early (`if (!p) return; p->v = 1;`).
- **`for` headers.** The step (`p = p->next`) is judged only when the frame comes from the
  loop's body (`CSourceIndex.loop_body_lines`), never when the loop is entered with a stale
  `p`; a test that goes through a variable the header assigns is not judged.
- Accesses are judged before the line's own `free()` calls are replayed, so the line's
  first accesses see the pre-free state.
- Verdicts surface on the *next* snapshot as `MemoryWarning`s (`line` is the access
  line, not the stop's line). The local that received a value from freed or
  out-of-bounds memory is tainted (`uaf_read` / `oob_read`) until a line in that frame
  assigns it again or the frame returns.
- `dangling` hazards are recomputed at every stop from pointer values: any local data
  pointer (typedefs, `void *` and pointers to rows included, function pointers not) holding
  the address of a `FREED`, tcache-detected or `PURGED` block.
- Leaf values come from the frame's already collected variables, so the common
  `p->field` and `a[i]` cost no extra round trip; nested bases are evaluated level by
  level and never on NULL. The 24-node AVL trace costs about 8% more time with the
  analyzer enabled.

**Known limits.** An access on the last line before exit, or one that crashes the
program, has no next stop to report it (the Valgrind audit still does). `free(p);
x = p->v;` on one line is missed. Pointer arithmetic (`*(p + i)`), interior pointers and
casts of expressions are not followed.

### 3.10 Live leak detection

The leak pass (`inspect/leak_detector.py`) runs on every stop right after the pointer crawl
(before the logical projection, value origins and memory safety passes) and answers one
question: is every tracked live block still reachable? A block that
is not is reported once, as a `leak` `MemoryWarning` on the line that dropped its last
reference. The rule that binds every choice below: **no false positives**. When a verdict
cannot be proven, the step says so (`leak_check`) and reports nothing.

**Verdict gates.** A step is judged only when all of these hold; otherwise it reports the
first failing state and emits no leak:

| `leak_check` | Condition that fails |
| --- | --- |
| `untracked` | The ledger is exact ([§3.8](#38-heap-lifecycle)) |
| `inconclusive` | No roots are hidden (sticky, see *Hidden roots*) |
| `inconclusive` | No journaled allocator call is still in progress at this stop (`HeapLedger.lagging`, this stop only) |
| `truncated` | The crawl was not cut by `max_graph_nodes` |
| `inconclusive` | No visible stack aggregate hides a pointer behind a nested struct or union member (an unnamed or untagged one counts by its real members), or a type whose layout `ptype` could not resolve, an incomplete struct or union included, by tag or typedef (`TypeResolver.pointer_nesting`) |
| `inconclusive` | The raw scan fits `leak_scan_max_bytes` (256 KiB) and every range reads |
| `inconclusive` | No reached container whose words nobody could read may hold a pointer (see *Suspect words*) |
| `inconclusive` | The pass raised: it is logged and the raw-word cache dropped (`TraceAbort` still propagates) |

Only `complete` steps emit leaks and advance each block's `last_reachable_step`.

**Hidden roots and pinned blocks** (`inspect/exactness_gate.py`). With exact accounting
from the journal, the only remaining uncertainty is where pointers may live that no scan
reads. Before a line is stepped, `ExactnessGate.check` looks for two cases:

- *Pinned blocks* (`HeapLedger.pin`). A value handed to a library call outside
  `NEVER_RETAINS` (`putenv(s)`, `setvbuf(f, buf, …)`, `tsearch(key, …)`) may be kept in
  library memory, so every tracked block it points into is a root from then on and is
  never judged. A call through an expression (`(*fp)(s)`, `ops.put(s)`, `pick()(s)`)
  may be such a call, so it pins too. A parenthesised type made of C type words or
  standard typedefs (`(uintptr_t)(p)`, `(bool)(p)`) is a cast, not a callee. A computed argument (`tsearch(strdup(k), …)`) has no name to read:
  every block allocated until the line's frame resumes is pinned (`settle`). Named
  values are read again when the frame resumes, so `s = strdup(t); putenv(s);` on one
  line pins the new block. Function-like macros that only wrap user code are looked
  through; a macro that reaches a retaining call stays a call. Pinned blocks are roots in
  the live scan and globals in the exit report; the library's memory is never read.
- *Hidden roots* (`HeapLedger.hide_roots`, sticky `inconclusive`): a line that starts a
  thread (`pthread_create`, `thrd_create`; GDB's `=thread-created` backs this up for
  spawns no stepped line shows, and a thread already running at the first stop, started
  by a constructor, hides them before step 1 is built), since other threads' stacks are
  never inspected; a
  one-line loop handing a library values the loop itself sets; user code that may reach
  a retaining library call while no stop sees it (a helper stepped over in `over` mode,
  a callback handed to a library, a call through an expression). In that unseen code a
  call through an expression counts as a retaining one, since the pointer may hold
  `putenv` itself; in `over` mode so does what a call through a pointer (`(*hook)(n)`,
  `hook(n)`) lands in. A callback is looked for in every library call that may run one,
  `qsort` and `bsearch` included (they keep nothing themselves): a function named in the
  arguments (`cmp`, `&cmp`, `desc ? a : b`) or a variable whose type is a function pointer,
  typedefs resolved: a local by its declared type (`TypeResolver.is_function_pointer`), a
  variable of the file (`CSourceIndex.file_scope_names`) by what `ptype` answers for its
  name (`names_function_pointer`). A callback read from a struct
  member (`qsort(v, n, s, ops->cmp)`) is not recognised. Last, a source that declares
  `_Thread_local` / `__thread` variables, from the first step.

A tracked block handed by address to `argz_*` / `envz_*` (which reallocate it inside
libc) turns the ledger inexact instead ([§3.8](#38-heap-lifecycle)).

**Recording windows.** The execution before a window's start runs natively, unseen by
any stop, so the opening stop closes the gaps conservatively:

- *Step 0.* `SnapshotBuilder.open_window` replays the whole journal with `step = 0`:
  every allocation and free made before the window, exact as ever.
- *Retention before the window.* A sentinel hit on any line where `ExactnessGate` could
  pin or hide roots (`retention_lines`, a static superset) gives sticky `inconclusive`
  (`ran_unseen`), as does a thread started during the fast-forward.
- *Suspended callers.* Frames below `main` at the opening are mid-line, so a pre-window
  block may sit only in their temporaries (`both(strdup(x), make(y))` with the window
  inside `make`). Every block alive at the opening is a *provisional root* until a stop
  returns to `main`: it keeps the block alive but never proves it reachable. It covers
  only a block still allocated before the window and never proven since; a later block
  at the same address, or one a real root proved, is judged like any block of the window.
- *Retention after the window.* The tail after the stop bound is unseen too: the
  sentinels are armed again for it, every line suspended on the call stack at the stop
  counts as run (it finishes natively, and resuming from a line's own breakpoint counts
  no hit), and `SnapshotBuilder.close_window` applies the same sticky rule, as does a
  thread started in the tail. The exit report is then unknown (`heap_exit: null`),
  never a false "lost" for a block libc or another thread holds.
- *Lost before the window.* A pre-window block judged lost without any proof of
  reachability inside the window was lost out of sight: it is marked leaked with
  `LeakSite(step=0, line=0)`, gets no line-attributed warning and counts in
  `lost_before_window_*`.

**Evidence tiers, cheapest first** (`inspect/leak_evidence.py`, `heap/reachability.py`):

| Tier | Source | Cost |
| --- | --- | --- |
| E1 | Scalar and pointer values of every visible variable, leaf and cached callers, plus values in flight: from a returning callee (`Stepper.transit`), returned mid-line by a callee into a pending call (`both(make(a), make(b))`, `Stepper.returned`), blocks a library call allocated on a line that then stepped into a user call (`both(strdup(x), make(y))`), kept until a stop returns to that frame, and blocks allocated by a function's last line, held by the return register on its closing brace | None: already in `FrameSnapshot` |
| E2 | Words the pointer crawl decoded per container: pointer and integer fields, table slots, pointer-array items, each container with a `complete` flag. Words of a tracked live block are its *contents*; words of any other container (a stack or data struct, an untracked block) are roots | None: already in `CrawlResult.decoded` |
| E3 | Address-like elements of the inspected arrays | None: already in `ArraySnapshot` |
| E4 | Raw words of `[&__data_start, &_end)`: `.data` then `.bss`, every global and function-scope `static` | Raw read, candidate steps only |
| E5 | Raw words of *opaque* tracked blocks: not completely decoded by E2, or whose type does not span the whole allocation | Raw read, candidate steps only; cached per block |

A word `w` reaches block `b` iff `b.start <= w < b.start + max(b.size, 1)`, so interior
pointers (`text += 2`, `buffer + 8`) keep a block alive. `reach()` is a pure BFS over a
sorted interval index: roots first, then the contents of every block reached.

- **The fast path.** When E1 to E3 (plus cached E5 words) reach every tracked block, the
  step is `complete` and the pass sends **zero** debugger commands. The 24-node AVL
  trace takes this path on every step and sends no memory read.
- **Candidate steps.** When some block stays unreached, the pass issues **one**
  `read_memory_many` batch of `-data-read-memory-bytes` commands: E4 plus every opaque
  block whose words are not cached. The layout probe (`sizeof(void *)`, `&__data_start`,
  `&_end`; `inspect/inferior_layout.py`) and the `sizeof` of each crawled type are
  memoised setup, sent lazily in one `evaluate_many` on the first candidate step that
  needs them. Over budget, or if any range fails, nothing is judged (`inconclusive`).
  Words are split with the measured word size and the host byte order, so nothing
  assumes an ISA.
- **The E5 cache** (`RawWordCache`) is dropped whenever the call stack changed, the line
  just executed contains `return`, closes its function, or belongs to a statement that may
  write heap memory (`heap_effects.may_mutate_heap` over
  `CSourceIndex.enclosing_statement`); a block leaves it when it is released (the check
  walks the cached starts, not every block the ledger ever saw). Here the
  bias is the reverse of the access analysis: every assignment counts unless its target is
  a plain variable or the first `=` of a declarator (`memory_writes.py`), so `((void **)buf)[0] = p`,
  `*(p + 1) = q` and a write split over lines all drop the cache. A write hidden in an
  object-like macro is not seen.

**Suspect words.** A block can also be held by memory nobody decoded: an untracked heap
table, a struct field typed `void *`, a pointer array beyond the element cap. After the
second reach, if blocks are still unreached, the pass looks for *suspects*: words that
may point into such memory. Typed suspects are E1/E3 values and E2 field targets whose
declared type may point at pointers (`T **`, `void *`, a struct holding pointers, a
struct whose layout is unknown); untyped suspects are E4 words and raw E5 words. A suspect
counts only when it is not inside a tracked block, not a stack address and lies in the
`ContainerZone`: the brk heap `[&_end, &_end + RLIMIT_AS)` (the inferior's address-space
limit bounds how far it can grow, and randomisation is off; without `prlimit` the program
inherits the debugger's limit, and the zone uses that one; either is capped at the hard
limits in force, `sandbox/limits.inferior_address_space_bytes`) or the
shared-library / `mmap` window below the stack (glibc's big blocks). If a suspect lands in
memory with no complete decoded entry, the step is `inconclusive`. Text read as a word
(`"walk"` is `0x6b6c6177`) falls between the two ranges and never passes for a pointer.

**Attribution** (`_loss_site`). The leak line is the line executed since the previous
stop, in that stop's function. When the previous leaf frame returned during the step
(the previous call stack is not a prefix of the current one), it is instead the
call-site line of the deepest surviving common frame, as recorded at the previous stop:
a discarded return value (`make_node(4);`), a local dying at return (`drop_local();`) and
an overwrite of a returned pointer (`spare = make_node(6);`) are all blamed on the
caller's call line. The warning's `expression` is the *holder*, the expression that
referenced the block at its last proof: the crawl path from a frame variable
(`chain->next`, the shortest one) or the variable name. `last_reachable_step` lets the
UI say when the loss happened inside a window of unjudged steps.

**Leak kinds** (`leak_kinds`). Among the blocks lost on one step, a block pointed to
(start or interior) by another newly lost block is `indirect`; otherwise it is
`definite`. A group of lost blocks with no definite member (a cycle) promotes its
lowest-address block. Each block gets exactly one warning.

**Leaked cards.** Leaked blocks are drawn as `status: "leaked"` cards replayed from the
ledger (their last observed fields and edges), with no memory read, for the rest of the
trace. Only the `max_leaked_cards` (8) newest typed ones are drawn, and
`LogicalGraphBuilder` ignores them.

**Exit report** (`inspect/leak_exit.py`). When `main` returned normally (after a
window's native tail too, reading every live block afresh), the detector
categorises the tracked blocks still allocated the way Memcheck does. Roots are E4 only
(the frames are gone); contents are the last stop's decoded words plus fresh E5 reads, in
one batch under the same budget. Those decoded words are dropped, and every live block
read afresh, when code no stop shows may have changed them: the last stop's statement may
write the heap (`l->next = calloc(…); }`), it was below `main`, or it has no crawl. A block reached from a start pointer is
`still_reachable`, one reached only through interior pointers is `possibly_lost`, and the
rest, together with every block already reported leaked, is `lost`. `exit()`, a crash, a
timeout, an inexact ledger, hidden roots, a failed or over-budget scan, or a suspect
landing in undecoded memory give `heap_exit: null`. The journal is drained first, so frees
on the last lines stepped count.

**Cost.** Gathering E1 to E3 only re-reads the stop's own results. The pass adds at most
one MI batch per step, and none on steps whose typed evidence reaches every block;
`TypeResolver` may send one memoised `ptype` per new aggregate spelling per session.

### 3.11 Valgrind Memcheck pipeline

`run_memcheck(code, stdin, settings, *, cancel_event)` (`valgrind/runner.py`) is
synchronous and self-contained, built on the process handling shared with Callgrind
(`valgrind/process.py`: `valgrind_limits`, `run_valgrind`, `read_whole_lines`,
`clean_valgrind_log`) and on `read_capped` (`sandbox/output.py`); the audit route runs it
on a registry worker under the same concurrency bound as traces.

1. A private `audit-XXXX` workspace; the same `compile_c()` as traces.
2. One Valgrind process under the inferior's limits (1 GiB address space, because
   Memcheck keeps shadow memory) in its own process group, with stdin from a file or
   `/dev/null`. `run_valgrind` owns the limits: it execs Valgrind through `prlimit`, or,
   on a host without it, applies the same limits right after spawn
   ([security.md §5](security.md#5-process-isolation-with-prlimit)):

   ```text
   valgrind --tool=memcheck --leak-check=full --show-leak-kinds=all --track-origins=yes
            --num-callers=24 --error-limit=yes --child-silent-after-fork=yes --vgdb=no
            --xml=yes --xml-file=… --log-file=… --xtree-memory=full --xtree-memory-file=…
   ```

3. An 8 s wall clock; on timeout the whole group is killed and `status: "timeout"` keeps
   every diagnostic written before the cut-off. `run_valgrind` also polls the slot's
   cancel event every 50 ms; a cancelled run is killed after 0.5 s of grace, nothing is
   parsed, and the result is `status: "error"` with a "cancelled" detail (no client
   reads it).
4. **Parsing.**
   - `xml_parser.py` feeds the XML (protocol 4) to an incremental pull parser and
     consumes each complete top-level element as it closes, so a file cut off mid-write
     still yields every complete record (at most 500). Any input declaring a DTD or
     entity is rejected outright.
   - In XML mode Valgrind suppresses its text `HEAP SUMMARY`, so exact heap totals come
     from the xtree memory report. That keeps the audit to a single run. The xtree file
     is read like a Callgrind profile (`read_whole_lines`): up to 16 MiB and only up to
     its last newline, so a `totals:` line cut by SIGKILL or the file-size limit is
     never read as a smaller heap total. A program that never allocated gets a whole
     `totals: (null)` line and no cost records, which reads as zero heap totals.
   - Leak categories (`definitely`, `indirectly`, `possibly lost`, `still reachable`,
     `suppressed`) come from loss records; diagnostics carry kind, `what`, the stack with
     `is_user_code` frames, `occurrences` from `<errorcounts>`, and `aux`: each
     auxiliary note (`Address 0x… is 0 bytes inside a block of size 16 free'd`,
     `Block was alloc'd at`) with the `<stack>` that follows it, if any. A record cut off
     mid-write is dropped whole, so a truncated stack is never shown.
   - **The xtree file.** `valgrind/callgrind.py` is a generic reader of the Callgrind
     profile format (M16 reuses it): `events:` / `positions:` / `totals:` / `summary:` /
     `desc:` headers, `fl=` / `fi=` / `fe=` / `fn=` / `cfi=` / `cfl=` / `cfn=` with `(id) name`
     compression, `calls=<count>` lines bound to the one cost line that follows, relative
     positions and missing trailing costs. Blank lines never reset context and a malformed
     line is skipped, so a cut-off report keeps every record before the cut; an empty
     `totals:` / `summary:` is ignored, and a malformed cost line after `calls=` drops
     that call (and its `cfi=`) instead of binding the next line. A `fi=` / `fe=` file
     holds for every later cost line until the next `fl=` / `fi=` / `fe=`, across
     `fn=` too: Callgrind closes a function that ended in another file with `fe=` before
     the next `fn=`, writes `fl=` only when the function's own file changes, and
     `callgrind_annotate` reads it the same way.
     `valgrind/xtree_memory.py` reduces it to the heap totals and to
     `AuditResponse.heap_sites`: the heap cost charged to each user-source line, summed
     per `(file, line)`. A *site* is a call from a user line into non-user code
     (`printf` allocating its stream buffer, `strdup`) or a user line's own cost: Valgrind
     hides the allocators it replaces, so `p = malloc(n)` shows as a cost of the line
     itself, and its callee names are the allocator calls the code on that line makes
     (comments and string or character literals are blanked first, so
     `p = malloc(n); /* was calloc(n, 1) */` names only `malloc`, and member calls
     such as `ops->free(q)` or `pool.free(q)` are no allocators). Calls
     between user functions are not sites; their cost is charged where the callee reaches
     the allocator.
5. **Report.** Valgrind's text log is empty in XML mode, so `report.py` renders the
   familiar human-readable report from the parsed results (it round-trips through the
   text parser), prefixed with Valgrind's own warnings stripped of PID prefixes (`==pid==`
   and `--pid--`) and sandbox paths.
6. **Outcome.** A report that is not whole (the XML never closed, or the xtree lost its
   heap totals) stays `completed` with a "cut off" detail, which the Memory Audit tab
   shows in its verdict (with the *Incomplete* tone when nothing was found). If such a
   report also carries Valgrind's out-of-memory message (in its log or stderr), the
   audit is `status: "error"` with an out-of-memory detail. The tab lists the
   diagnostics read before the stop for an error or a timeout as well. A whole report is never an error, whatever the
   program prints. `is_clean` holds only for a whole,
   completed report with no crash, no error records, no leaked bytes, and nothing in use
   at exit.

### 3.12 In-GDB extension

`gdb/ext/tracelab_gdb.py` runs inside GDB's embedded Python (stdlib and `gdb` only; GDB
≥ 13 with Python ≥ 3.10). GDB `source`s it by absolute path from the installed package
at session start; auto-load stays off. It registers `gdb.MICommand`s that answer on the
existing tokenized MI channel with one JSON string each, so tokens, ordering, the guard
tick, cancellation and timeouts are unchanged and no extra pipe or descriptor exists.
`gdb/extension.py` is the backend's typed client (`GdbExtension`), decoding replies into
frozen dataclasses.

| Command | Reads |
| --- | --- |
| `-tracelab-hello` | Protocol number (`PROTOCOL`, checked at start), GDB and Python versions, pointer size, byte order |
| `-tracelab-frames` | Every user frame's variables, as `-stack-list-variables --simple-values` lists them, through `Frame.read_var`; bounded by `max_stack_frames` |
| `-tracelab-symbols` | DWARF declaration lines and argument flags of frame 0's locals, innermost binding first |
| `-tracelab-crawl` | Typed struct fields of the blocks reachable from given roots; one cached layout per type, one `read_memory` per block (none for a zero-sized GNU empty struct), bounded by `max_nodes`. `skip` lists the `FREED` blocks only: one purged address per block ever freed would slow every later stop |
| `-tracelab-journal-arm` / `-tracelab-journal-spill` | Arm the journal's lap spill; return spilled laps as base64 pages ([§3.8](#38-heap-lifecycle)) |

The split is strict: **the extension reads; the backend decides.** Arguments are one JSON
object of integers and DWARF type names (`gdb.lookup_type`); nothing passes through
`parse_and_eval` or `exec`, no command selects a frame or resumes the inferior, and
every command is bounded so program data cannot make it loop. Stepping stays in the
backend (`-exec-*` from inside an MI command changes how stops are reported). The only
memory the extension writes is the journal header's `reserved`, `laps` and `lost` words
(the last only to OR in the overflow bit) and the records of a lap it just copied out.

**Cost.** On the 24-node AVL trace (2,490 stops, median of 5 local runs without
coverage) the extension cut `-data-evaluate-expression` commands from 40,627 to 2,841 and
`-stack-list-frames` from 3,196 to 706; the trace takes 4.56 s, against 6.11 s when the
plan was measured and 5.55 s for the legacy MI paths on the same machine. CI gates count
MI commands, not wall time.

### 3.13 Valgrind Callgrind profiler

`run_callgrind(code, stdin, simulate_cache, settings, bind_now, *, cancel_event)`
(`valgrind/profile_runner.py`) mirrors the Memcheck audit: a private `profile-XXXX`
workspace, `compile_c()` without the journal shim, then one Valgrind process under the
same limits and cancellation (`run_valgrind`), in its own process group, with stdin
from a file or `/dev/null`:

```text
valgrind --tool=callgrind --toggle-collect=main --separate-recs=2 --dump-instr=no
         --compress-pos=no --child-silent-after-fork=yes --vgdb=no
         [--cache-sim=yes --I1=32768,8,64 --D1=32768,8,64 --LL=8388608,16,64]
         --callgrind-out-file=… --log-file=… ./target
```

- **Scope.** `--toggle-collect=main` counts only while `main` is on the stack, so the
  dynamic loader's ~100 k start-up instructions do not drown a small program; libc called
  from `main` is counted, constructors and `atexit` handlers are not.
- **Symbol binding.** `bind_now` (request field, default `true`, echoed in the
  response) runs Valgrind with `LD_BIND_NOW=1` in its environment (`callgrind_env`;
  `run_valgrind` takes an optional `env`). The loader then resolves every library symbol
  before `main`, so the first `malloc` or `printf` call does not run
  `_dl_runtime_resolve` / `_dl_fixup` / symbol lookup inside the collected range (678 `Ir`
  on the recursion fixture, more than half of `main`'s inclusive cost on a small
  `malloc`/`printf` program). `bind_now: false` removes `LD_BIND_NOW` from the
  environment, even when the server itself was started with it, to show lazy
  binding through the PLT/GOT.
- **Cache.** The geometry is a code constant, never a setting or the host's: 32 KiB
  8-way I1 and D1, an 8 MiB 16-way LL, 64 B lines. The response reports the geometry
  Callgrind echoed in its `desc:` headers (`valgrind/profile.parse_cache_geometry`), or
  the constant when a cut-off file lost them; `cache: null` means an `Ir`-only run, so
  zeros never pass for "no misses". `Ir` totals are identical with and without the
  simulation, which costs about 3× the run time on a memory-heavy program.
- **Timeout.** `profile_timeout_sec` (15 s, `TRACELAB_PROFILE_TIMEOUT_SEC`). On timeout the
  group gets SIGTERM and 2 s of grace before SIGKILL: Callgrind writes a whole profile on
  SIGTERM, so `status: "timeout"` carries the costs up to the cut-off. A program that
  ignores SIGTERM is killed before the dump and the detail says so.
- **Reading.** The output file is read up to 16 MiB (the inferior's file-size limit);
  text after the last newline is dropped (Callgrind ends every line with one), so a line
  cut by the read cap, by the file-size limit or by SIGKILL mid-write is never parsed as a
  smaller cost. `complete` holds only once the trailing `totals:` line is read
  (`summary:` heads the file, so a cut dump still has totals but is not complete).
- **Reduction** (`valgrind/profile.py`, pure). Self costs are summed per function and per
  user line (`is_user_file(file, SOURCE_NAME)`, every row keyed by `(file, line)`);
  `EVENT_FIELDS` maps event names to `ProfileCosts` fields in whatever order the file
  lists them. Inclusive costs need care, because a recursive call's inclusive cost
  already contains every deeper level. With `--separate-recs=2` Callgrind names deeper
  recursion levels `fn'2`, so a call to the bare `fn` is an *outermost* activation that
  no other activation of `fn` encloses:
  - a function's inclusive cost is the sum of the calls to its outermost activation, exact
    for self and mutual recursion (`a → b → a`); `main` is entered from `(below main)`
    on a normal exit, `exit()`, a crash and SIGTERM alike. A function with no recorded
    entry (only a cut dump loses it) falls back to its self cost plus the outermost
    calls it made, which under `--toggle-collect=main` is exactly the totals for `main`;
  - a line's inclusive cost is its self cost plus its calls to outermost activations of
    *other* functions, so recursive calls are not added again. In mutual recursion a
    line of `a` calling `b` still includes the deeper `a'2` activations' share of that
    line's self cost, so it can over-count; it is capped at its function's inclusive
    cost;
  - every inclusive cost is clamped to the program totals, so no percentage exceeds
    100 %. The editor heat uses each line's self cost in the active metric (`Ir` by
    default);
  - user instructions without line info sit on line 0: they count toward `user_self`
    and their function's self cost, but never get a line row (neither does a line
    below 1 from a malformed relative position), so the line rows can sum to slightly
    less than `user_self`.
  - Functions are keyed by name and user-or-library. `-O0 -fno-inline` does not stop
    `always_inline` functions from being inlined: a user function that uses one from a
    header (the SIMD intrinsics, for example) gets a second, library row under its own
    name for the header's lines, and their cost is left out of `user_self`. The table
    keeps every user function plus the library functions with the most inclusive `Ir`, up
    to 64 rows (`functions_dropped` counts the rest).
- **arm64.** Valgrind's arm64 decoder classifies a plain `B` branch as a call
  ([KDE bug 529455](https://bugs.kde.org/show_bug.cgi?id=529455), in every release up
  to at least 3.28; no Callgrind option avoids it). Self costs and totals stay exact, but
  call counts are inflated (`fib(20)` reports 32,837 calls instead of 21,891) and the
  shadow call stack drifts, so later calls from `main` are charged to an earlier callee.
  `call_graph_reliable` (`platform.machine()` is not `aarch64`/`arm64`) tells the
  frontend, which then hides the *Calls* and *Inclusive* columns and says why. An endless
  loop with an unconditional back edge (`for (;;)`) is a never-returning call per pass
  there, so Callgrind runs out of address space in about a second: that ends as
  `status: "error"` with an explanation, never as an empty completed profile.
- **Wire hygiene.** Library rows report `file: ""`, user rows `target.c`; the `cmd:`
  line and every `fl=` path stay on the server. The log drops Valgrind's banner and the
  host cache auto-detection lines (`warning: L3 cache found`, which describe the host CPU
  before the fixed geometry overrides it), PID prefixes and the workspace path. The
  program's stderr drops Valgrind's `--pid:tid:` debug lines (the address-space dump it
  writes there on running out of memory names sandbox paths), for Memcheck too. Internal
  errors report only the exception type; the exception itself goes to the server log.

## 4. Wire contract v6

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
| `TraceStartRequest` | `action: "start"`, `code` (≤ 64 KiB), `stdin` (≤ 64 KiB, optional), `trace_mode: "into" \| "over"`, `window: RecordingWindow \| null` |
| `RecordingWindow` | `start`, `stop`: `WindowBound \| null` (at least one); no `start` records from `main`, no `stop` records to the end |
| `WindowBound` | `line` (≥ 1), `hit` (1–1,000,000, default 1): the `hit`-th GDB breakpoint hit on `line` since the program started |
| `AuditRequest` | `code`, `stdin` |

### Server to client

`TraceEventMessage` is the union of the four events.

| Event | Fields |
| --- | --- |
| `ExecutionSnapshot` (`event: "snapshot"`) | `schema_version: 6`, `step`, `line`, `source_file`, `call_stack` (outermost first), `arrays`, `graph`, `logical_graph`, `stack_frames`, `value_origins`, `memory_warnings`, `heap: HeapStats` (`null` only in upgraded v4 recordings), `stdout_delta`, `status: "running"`, `window: WindowOpening \| null` (set on the first snapshot of a window with a start: `start_line` as resolved, `hit`) |
| `CompletedEvent` | `total_steps`, `exit_code`, `signal` (`SIGSEGV`, …), `stdout_delta` (output after the last snapshot), `heap_exit: HeapExitReport \| null`, `window: WindowOutcome \| null` (`start_reached`, `stop_reached`, `stop_line`, `tail_fast_forwarded`; null without a window) |
| `ErrorEvent` | `error_type` (`ServerBusy`, `TimeoutError`, `StepLimitExceeded`, `DebuggerError`, `InvalidRequest`, `InvalidWindow`, …), `detail` |
| `CompileErrorEvent` | `stderr` |

### Snapshot building blocks

| Model | Notes |
| --- | --- |
| `ArraySnapshot` | `kind: "array" \| "matrix"`, `elements` (1D) or `rows` + `dimensions` (matrices; an `int **` row that is NULL or freed is `[]`), `is_compound`, `capacity`, `active_indices` (proven cursor → value), `access: MatrixAccess` (`row_var`, `row_val`, `col_var`, `col_val`, `target_repr`), `frame_depth` (index into `call_stack` of the owning frame) |
| `CompoundElement` | One struct element of a value-struct array: scalar `fields`, `label`, `value`, `secondary`, `address` |
| `GraphSnapshot` | Physical `nodes` and `edges`, plus `logical_graph` |
| `GraphNode` | `id` (address or `vertex-i`), `type`, `c_type`, `label`, `fields`, `status: "active" \| "freed" \| "leaked"`, `is_freed`, `is_dangling`, `pointers` (locals or `table[i]` slots pointing at it), `self_ref_order` (self-referential fields in declaration order), `freed_via: "free" \| "tcache" \| "realloc"`, `freed_by`, `allocation: AllocationSite \| null` (tracked blocks), `leak: LeakSite \| null` (leaked blocks) |
| `GraphEdge` | `source`, `target`, `label` (the real field name), `field_order_idx`, `directed`, `is_active_edge`, `active_metric_label` |
| `LogicalGraphPayload` | `nodes`, `edges`, `is_forest` |
| `StackFrames` | Leaf `locals` and `hazards`; `callers: CallerFrame[]` (outermost first: `depth`, `function`, `line` of the call site, `locals`, `hazards`) |
| `LocalHazard` | `kind: "dangling" \| "uaf_read" \| "oob_read"`, `address`, `freed_via`, `line`, `expression` |
| `MemoryWarning` | `kind: "use_after_free" \| "out_of_bounds" \| "leak"`, `access: "read" \| "write" \| null` (`null` only for `leak`), `line`, `function`, `expression` (for `leak`: the holder, or `block 0x…`), `pointer` (for `leak`: the holder's root variable), `address`, `freed_via`, `index`, `length`, `target`, and for `leak`: `allocation`, `leak_kind: "definite" \| "indirect"`, `last_reachable_step` |
| `AllocationSite` | `line`, `function`, `size` (requested bytes), `step` (the stop that observed the allocation; `0`: before a recording window) |
| `LeakSite` | `line` (the line that dropped the last reference), `function`, `step`, `kind`, `holder`; step and line `0` for a block lost before a recording window |
| `HeapStats` | `live_bytes`, `live_blocks`, `total_allocated_bytes`, `total_allocs`, `total_freed_bytes`, `total_frees`, `leaked_bytes`, `leaked_blocks`, `peak_bytes`, `untracked_blocks`, `leak_check: "complete" \| "truncated" \| "inconclusive" \| "untracked"`, `lost_before_window_bytes`, `lost_before_window_blocks` (included in `leaked_*`). Tracked blocks only |
| `HeapExitReport` | `still_reachable_*`, `possibly_lost_*` and `lost_*` bytes and blocks, `blocks: ExitBlock[]` (`address`, `size`, `allocation`, `state`) |
| `ValueOrigin` | `array`, `index` |

A scalar is an integer, a finite float or text. A `long double` no double can hold keeps
GDB's digits as text (`"1e+400"`), and any other non-finite float is sent as `"Infinity"`,
`"-Infinity"` or `"NaN"`, never as `null`.

### Audit and profile responses, versioning

`AuditResponse` carries `status` (`completed`, `compile_error`,
`timeout`, `error`), `is_clean`, `compile_error`, `detail`, `exit_code`, `signal`,
capped `stdout` / `stderr`, the rendered `log`, `heap_summary`, `leak_summary`,
`errors: ValgrindDiagnostic[]` (each with `stack: ValgrindFrame[]` and
`aux: ValgrindAux[]`, a note's `text` with its own `stack`, which replaced v4's
`auxwhat: string[]`) and `heap_sites: HeapSiteCost[]` (`file`, `line`, `function`,
`callees`, current, total and freed bytes and blocks).

`ProfileRequest` is `code`, `stdin` and two strict booleans, `simulate_cache` (default
`false`) and `bind_now` (default `true`). `ProfileResponse` carries the same `status`
values, `compile_error`, `detail`, `exit_code`, `signal`, capped `stdout` / `stderr` and
the cleaned `log`, plus `complete`, `call_graph_reliable` (false on arm64,
[§3.13](#313-valgrind-callgrind-profiler)), `bind_now` (echoes the request),
`cache: CacheGeometry | null` (`simulated: true` and the `I1` / `D1` / `LL` levels),
`totals` and `user_self` as `ProfileCosts` (`ir`, `dr`, `dw`, `i1mr`, `d1mr`, `d1mw`,
`ilmr`, `dlmr`, `dlmw`), `functions: FunctionCost[]` (`name`, `file`, `is_user`,
`calls`, `self_cost`, `inclusive_cost`), `functions_dropped` and
`lines: LineCost[]` (`file`, `line`, `function`, `calls`, `self_cost`,
`inclusive_cost`). Neither changes `SCHEMA_VERSION`, which versions trace snapshots and
recordings.

**Versioning.** `SCHEMA_VERSION` is bumped whenever a snapshot field is added, removed or
changes meaning; v4 added `memory_warnings` and the frames' `hazards`, v5 the `heap`
stats, leak warnings, leaked nodes, allocation sites and the exit report, v6 recording
windows (`window` on the request, the first snapshot and the completion, step 0, the
`lost_before_window_*` counters and `InvalidWindow`). The frontend
(`api/contracts.ts`) checks only the discriminator and the version at run time, since the
server validates every model before sending it. A snapshot of any other version raises
`SchemaMismatchError` and is never rendered; the message says whether to restart the
backend (older server) or reload the page (newer server). Recorded fixtures can predate a
field, so newer fields are read through defensive helpers (`callerFrames`, `arrayDepth`,
`memoryWarnings`, `scopeAt`). Live frames stay strict (a v5 backend still raises
`SchemaMismatchError`); only recordings are upgraded, on import
([§5.8](#58-recording-format)).

## 5. Frontend

React 19, TypeScript 6 (strict), Vite 8 (Rolldown), Tailwind CSS v4, zustand, Monaco
(bundled locally, no CDN loader), Cytoscape.js, lucide icons; Vitest with jsdom and
Testing Library. Monaco and Cytoscape are split into their own chunks.

### 5.1 Module map

| Path | Contents |
| --- | --- |
| `api/` | `contracts.gen.ts` (generated), `contracts.ts` (friendly names, runtime guards), `traceClient.ts`, `backendRequest.ts` (one JSON `POST` with typed `BackendRequestError` kinds: `busy` for 503, `unreachable` for a network failure or a proxy's 502/504, `rejected`, `protocol`, and `cancelled` whenever the signal aborts, during a body read too), `auditClient.ts`, `profileClient.ts`, `endpoints.ts`, `recording.ts` (recording format v1: build, serialize, strict parse), `demoRecordings.ts` (static demo: recording URL and fetch) |
| `lib/` | `cn.ts`, `demoMode.ts` (`IS_DEMO_MODE`, `REPOSITORY_URL`), `format.ts` (value classification), `cLexer.ts` (comment-, literal- and directive-aware C tokens with positions), `cCursor.ts` (lexical and directive context at a caret), `cDirectives.ts` (`#include` and `#define` scan) |
| `session/` | `traceStore.ts`, `runFailure.ts` (terminal event or refused import → banner model), `navigation.ts`, `frames.ts`, `onDemandStore.ts` (one on-demand request at a time, `isStale`), `auditStore.ts`, `profileStore.ts`, `profileViewStore.ts` (profile run options, scope and active metric), `workspaceStore.ts`, `editorStore.ts`, `breakpoints.ts` (`(file, line)` lists, edit remapping), `windowLines.ts` (window bounds follow edits), `sourceFiles.ts` (recorded file → editor buffer seam) |
| `features/editor/` | `CodeEditor` (Monaco, read-only while a trace is loaded), `ReplayLock` (the *Replay* lock and *Edit source*), `monacoSetup.ts`, `theme.ts`, `decorations.ts` (one builder per layer), `useDecorationLayer`, `useBreakpointGutter`, `codeBlocks.ts`, `coverage.ts` (heat, unreached blocks), `inlineValues.ts`, `hoverValues.ts`, `useValueHover` (runtime value, else static declaration), `useEditorOverlays` (execution heat worked out only while it is drawn), `EditorPane` (the editor, its overlays, heat sources and markers, the corner and the memory warning banner: the only shell piece that follows the frames), `HeatModeToggle` (*Heat: Steps \| Allocations \| CPU*), `useHeatSources` (which heat the strip shows), `EditorCorner` (the toggle and `ReplayLock` in one top-right row), `editorOptions.ts`, `cProviders.ts` (completion and signature-help adapters), `useCIntellisense` |
| `features/editor/intellisense/` | The Monaco-free C IntelliSense engine ([§5.9](#59-c-intellisense)): `types.ts`, `cLanguage.ts` (keywords), `tokenScan.ts`, `declarations.ts`, `symbolIndex.ts`, `scope.ts`, `memberAccess.ts`, `callContext.ts`, `libcCatalog.ts` (header list, symbol lookup, memoized signatures), `libcEntry.ts` (entry type and constructors), `libcDataIo.ts`, `libcDataString.ts`, `libcDataMath.ts`, `libcDataCore.ts`, `libcDataNumeric.ts` (the catalog entries by header group), `cSnippets.ts`, `completions.ts`, `signatureHelp.ts`, `staticHover.ts` |
| `features/controls/` | `ExecutionBar` with the `HeapReadout` chip (`heapReadout.ts`), `runProgram.ts` (the one Run entry point), `Timeline` with a call-depth profile (`depthProfile.ts`), the heap strip (`heapProfile.ts`), leak ticks and breakpoint hit ticks, `shortcuts.ts`, `breakpointActions.ts` (continue, reverse continue, run to cursor, toggle at caret; `useBreakpointHits` shares one hit pass per recording between the bar and the timeline), `timelineMarks.ts`, `RecordingWindowControl` (the *Window* popover), `windowModel.ts` and `WindowNotice` (a start never reached) |
| `features/inspector/` | Call stack (clickable caller frames), Locals (diffs, hazard tags) and the bit inspector (`bitView.ts`, `BitInspector`); `App` shows it as a column from the `lg` breakpoint (1024 px) up and below it as a drawer over the visualizers, opened by the header's *Call stack & locals* button and closed by it or Escape |
| `features/recording/` | `recordingIo.ts` (export, read, import), `RecordingMenu` (export / import buttons) |
| `features/report/` | Analysis report export ([§5.11](#511-analysis-report-export)): `model/` (section status, reproducibility metadata, trace / audit / profile analytics, `buildReport`, `collectInput`), `format/` (escapers, block model, SVG charts, HTML, Markdown, LaTeX, CSV + stored ZIP, JSON, SARIF, `renderReport`), `run/` (`autoRun.ts` orchestrator, `deliver.ts` download and print), `ui/` (`ExportReportButton`, the lazily loaded `ExportReportDialog`, `SectionRow`, `useReportExport`) |
| `features/demo/` | Static demo ([§5.10](#510-static-demo-mode)): `demoLoader.ts` (load state, stale guard, import), `demoCopy.ts`, `DemoBadge`, `DemoRunSlot`, `DemoBackendNotice` |
| `features/arrays/` | `arrayModel.ts`, `ArrayVisualizer`, `ArrayCard`, `MatrixCard` |
| `features/graph/` | `graphModel.ts`, `topology.ts`, `layouts.ts` (`layoutGeometry.ts`, `treeLayout.ts`, `layeredLayout.ts`, `listLayouts.ts`), `packing.ts`, `layoutPlan.ts`, `edgeBends.ts`, `nodeSvg.ts`, `fieldRows.ts`, `cyStyles.ts`, `cyRenderer.ts`, `useGraphCanvas.ts`, toolbar, legend, pointer badges, node inspector |
| `features/safety/` | `memorySafety.ts`, `MemoryWarningBanner` |
| `features/audit/` | `auditModel.ts`, `AuditPanel`, `DiagnosticCard`, `StackTrace` (main and auxiliary stacks), `HeapSitesTable`, `tones.ts` |
| `features/profile/` | `profileModel.ts` (rows, sorting, summary, CPU heat in the active metric), `profileMetrics.ts` (metrics, start-up frames, scope counts, min-share filter, cost breakdown, simulated access mix), `ProfilePanel` (run options), `ProfileControls` (scope, min share, active metric), `ProfileSummary`, `CostDistribution` (breakdown and access bars, CSS only), `FunctionsTable`, `HotLinesTable`, `costCells` (sortable headers, share bars, dashes, hidden-row count), `profileHelp` (ⓘ copy), `useSort.ts`, `CacheGeometryNote` |
| `features/visualizer/`, `features/shell/`, `features/io/` | Tabbed `VisualizerPanel` (`suggestTab`; the *Memory audit* badge is `auditIssueCount`, counted for every audit but a compile error, timed-out and failed ones included; each tab controls one `tabpanel` labelled by the selected tab), `Splitter` (a focusable `separator` with `aria-valuenow`/`min`/`max` in percent: arrows move it 2 %, Home / End jump to its bounds, only the primary button drags), `PresetPicker`, `StatusPill`, `FailureBanner`, and the stdin and program output drawer (`IoDrawer`: *Output* / *Input* tabs over one panel, a collapse button with `aria-expanded`, the stdin badge in UTF-8 bytes) |
| `lib/download.ts` | `downloadBlob`: one file download through a temporary anchor (recordings, reports) |
| `components/` | `Dropdown` (dark listbox; group headings are labelled by index ids, and the keys follow the listed, grouped order), `ErrorBoundary`, `IconButton`, `InfoTip` (help note portalled to `<body>`; a pinned note stays open while text inside it is pressed or selected), `layers` (the z-index scale of body-level layers: `modal` 50 < `tooltip` 60, so a note opened inside a dialog paints above it), `OutputDrawer` (collapsible raw text; reads collapsed while empty), `rovingFocus` (`onRovingKeyDown` / `rovingTabIndex`: a radio group or tab list is one Tab stop, the arrow keys, Home and End move focus and the choice, skipping disabled items), `useDismiss` / `useEscapeKey` (one shared Escape listener: each Escape closes only the most recently opened layer, so a note inside the export dialog or over the bit inspector closes before what is under it), `useModalFocus` (focus moves into a modal dialog, Tab cycles inside it, and focus returns to the opener on close) |
| `presets/` | Bundled C programs, each traced to completion by the backend before shipping, led by the showcase; `defaultPresetId()`; `recordings.test.ts` checks the static demo's recording of each |

### 5.2 Trace client

`api/traceClient.ts` wraps one `/ws/trace` session:

- every server event is delivered in order through `onEvent`;
- unless `cancel()` was called, exactly one terminal event is delivered. Connection
  failures are synthesized locally as `ServerUnreachable`, `ConnectionLost` or
  `ProtocolError`, so callers have a single completion path. A server terminal settles
  the connection and closes its socket before `onEvent` runs, so even a throwing callback
  cannot let the close add a second terminal;
- reconnection with exponential backoff happens only before the first snapshot: the
  socket never opened, the start request could not be sent, or the server answered
  `ServerBusy` (its frame, or a bare close code 1013 when sending the frame failed). The
  retry timer is armed before `onRetry` runs, so a `cancel()` there clears it. Once the
  attempts are used up a busy server ends as `ServerBusy`. A stream that drops mid-trace
  cannot resume, because its debugger session is gone;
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
  WSP[workspaceStore<br/>code, stdin, preset,<br/>sourceName, breakpoints,<br/>window persisted] --> RUN((run))
  RUN --> TS[traceStore<br/>frames, cursor, status,<br/>completion, terminal, failure,<br/>origin, playback, selectedFrame]
  FILE[recording file] --> IMP((import)) --> TS
  IMP --> WSP
  TS --> NAV[navigation.ts<br/>step over/into/out/back,<br/>continue, run to]
  TS --> FR[frames.ts<br/>scopes, caller pick]
  TS --> VIEWS[Inspector · Arrays · Graph · Safety banner]
  WSP --> AUD[auditStore<br/>one request, last report + source]
  WSP --> PRO[profileStore<br/>one request, last profile + source]
  AUD --> AP[AuditPanel]
  PRO --> PP[ProfilePanel]
  AP --> ED[editorStore<br/>line reveal requests,<br/>caret location, heat mode]
  PP --> ED
  ED <--> CE[CodeEditor]
```

- **`traceStore`**: one run at a time. The WebSocket connection lives in the store
  closure, never in React state, so starting or cancelling a run or unmounting a view
  cannot leak a socket. Incoming snapshots are buffered and appended every 40 ms, so a
  2,000-step trace renders smoothly. Only views that draw the recording subscribe to
  `frames` (the editor pane, the timeline, the execution bar, the I/O drawer); the `App`
  shell does not, so a flush never re-renders the visualizers or the inspector. State: `status` (`idle`, `connecting`, `streaming`,
  `completed`, `failed`, `cancelled`), `frames`, `cursor`, `completion`, `terminal`
  (the event that ended the run, kept for export), `failure` (`compile`, `runtime`,
  `connection`, `schema` or `import`, mapped in `runFailure.ts`), retry notice,
  `traceMode`, auto-play (`playing`, `speedMs` 40–1500, default 350), `selectedFrame`
  and `origin` (`live`, or `import` for a loaded recording). `run` sends the workspace's
  recording window with the start message and keeps it in `lastRequest`, so *Rerun*
  repeats it. `load(recording)` drops any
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
  why. Matching goes through a `FrameMatcher` built from `SourceLocation`s. The arrival
  flags and the program output after each stop are worked out once per `frames` array
  (cached in a `WeakMap`; the store never changes a frames array in place), and *continue*,
  *reverse continue* and *run to* scan from the cursor and stop at the first hit, so a
  step costs no pass over the whole trace.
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
  The recording window (`window: RecordingWindow | null`, also additive) is remapped the
  same way (`session/windowLines.ts`, `remapWindow`): a bound whose line is deleted is
  dropped, and so is a window left with no bound. Loading a preset clears it; importing a
  recording restores the recording's.
- **Recording windows in the UI** (`features/controls/`). The *Window* button beside the
  trace-granularity menu opens `RecordingWindowControl` (start and stop line and hit,
  each typed or taken from the editor's caret line, and *Clear*; disabled in demo mode with the
  demo reason) and reads `Window: L42 → L80` when set. The fields are derived: the
  user's edits while they were made over the current `windowRevision`, otherwise the
  saved window as it stands, so an untouched draft follows an edit remap, and an edited
  draft survives the popover closing (a click in the editor to move the caret) until
  *Apply*, *Clear*, or a replaced window: the store's non-persisted `windowRevision` is
  bumped by `setWindow`, a preset load and an import, never by an edit remap. The fields
  sit in a form (`Enter` applies), and a hit typed without its line is refused. `windowModel.ts` holds the pure
  wording (`describeWindow`: "Records from line 42 (3rd hit)") and `windowEdges`, which
  draws hatched caps on the timeline before step 1 and after the last step when a span
  ran natively. `heapReadout` appends "· 32 B lost before the window"; a start never
  reached shows `WindowNotice` under the failure banner.
- **`auditStore`** and **`profileStore`**: thin layers over `createOnDemandStore`
  (`onDemandStore.ts`): one request at a time; a newer run or a cancel aborts the
  in-flight request and its late reply is ignored. The last result is kept together
  with the source it was produced from (the profile also remembers whether it simulated
  the cache and ran with `LD_BIND_NOW`, which are not part of staleness), so `isStale`
  can tell when the editor has moved on. While a request is in flight, `pending` holds
  its source, so the report's auto-run can await a matching run instead of restarting it.
- **`profileViewStore`**: the *CPU & cache* tab's run options for the next profile
  (`simulateCache`, `bindNow`) and report view (`scope`, `minShare`, `metric`). The active
  metric is shared with `useHeatSources`, so the editor's *CPU* heat ranks lines by the
  same cost as the tables; it resets to `Ir` when a profile without a simulated cache
  arrives (`effectiveMetric` also falls back for any reader). Start-up frames
  (`isStartupFrame`) are recognised by shape, not by name: library code with no self
  `Ir` whose inclusive cost is the whole profile, plus Valgrind's `(below main)` label.
- **`editorStore`**: reveal-and-flash requests for the editor from other panels; each
  carries a fresh nonce, so jumping to the same line twice flashes it twice. The editor
  also publishes its caret location here, for run to cursor and `F9`. It also holds the
  heat mode (`execution`, `allocations` or `cpu`) and which optional sources are
  available (`heatAvailable`); `setHeatMode` ignores an unavailable source, and losing the
  source shown falls back to `execution`.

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
  (`int pivot = arr[high];`) with the local's current value, on the leaf frame's arrays
  only (a caller-scope card of the same name shows none). The badge column above each
  slot is sized for every cursor and every origin stacked on one slot.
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
- **Changed slots.** `findPrevious` diffs an array against the previous stop's array of
  the same name *and* `frame_depth`, so a recursive call's copy is never compared with
  its caller's; a new activation shows no changes. Snapshots without `frame_depth` (from
  an older backend) match by name.

### 5.5 Graph model and Cytoscape layout engine

The graph visualizer is a pipeline of pure modules ending in a thin Cytoscape adapter:

```text
ExecutionSnapshot ─▶ graphModel.buildViewGraph ─▶ topology.detectTopology ─▶ layouts.chooseStrategy
                         (view, grace, cards)          (shape)                 (+ smoothStrategy)
                                                                                      │
         useGraphCanvas ◀── cyRenderer.reconcile / runLayout ◀── layoutPlan.planLayout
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
  Cards get a tone: `live`, `pointed`, `freed`, `tcache`, `retained` or `leaked`.
- Edge labels are the real field names, plus the local bound to the active edge
  (`next (weight = 4)`). `labelOffset` staggers labels deterministically by hashing the
  edge's source, target and its index among the edges between that pair, so labels on
  crossing chords do not stack, parallel edges differ, and adding an edge elsewhere moves
  no other label.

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

**Placement** (deterministic and pure; `layouts.ts` chooses the strategy, runs the
anti-overlap guard and dispatches to `treeLayout.ts`, `layeredLayout.ts` and
`listLayouts.ts`, which share the types, spacing and container/grid placement of
`layoutGeometry.ts`):

- `treeLayout`: a tidy tree; a binary node's lone child keeps its side, using
  `self_ref_order`. Every subtree reserves its left and right reach from its root
  separately: the lone child's offset makes a subtree lopsided, and siblings are packed
  by those reaches, so sibling subtrees never overlap (the BST 50 / 30 / 70 / 40 / 60
  keeps 40 and 60 a full node apart). A parent with several children sits over the
  midpoint of its first and last child's centres, not over the middle of their row, so a
  lopsided child never ends up past its parent (the LL-heavy BST 50 / 40 / 60 / 30 / 20
  keeps 40 left of 50). In a reversed (parent-pointer) forest a slot is an edge index,
  not a side, so a lone child stays centred under its parent.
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
  radial anti-overlap guard enforcing `MIN_RADIAL = 155` px between card centres. `cose`
  runs synchronously and cools below `minTemp` after about 688 iterations, so its
  `numIter: 1000` cap is never reached; a lower cap would only stop it early.

**Independent structures** (`layoutPlan.ts`, `packing.ts`): the drawn graph is split
into weakly connected components (edges taken undirected, self-loops ignored; pointer
badges and `[FREED]` tags are overlays of their card, so they stay with it).

- One component: the global strategy above runs unchanged (`planLayout` returns
  `computePositions` and `computeBends` as they are).
- Two or more (a BFS `Graph` and its `Queue`, two lists, a tree and a detached freed or
  leaked card): each component gets its own topology (`detectTopology` on its nodes,
  with the forest hint when the whole graph is a parent-pointer forest) and its own
  strategy (`chooseStrategy` for the current mode, so a manual override applies to every
  component). An organic component settles on a headless Cytoscape core (`cose` from the
  lane seed, then `separate()`), so every position is final and the canvas applies it
  with `preset` (`LayoutRun.packed`). With `randomize: false` the result depends only on
  the card ids and sizes, the seed and the links, so `organicPositions` keeps up to 64
  settled components in a least recently used cache keyed by exactly those: a structural
  step re-settles only the components that changed. Bends are computed per component.
- Each component's box (`componentExtent`) covers its cards, the widest badge row over
  each card (`badgeWidth`), a root's self-loop (`LOOP_RESERVE = 56`), the apex of every
  bent skip edge, and a constant `BADGE_RESERVE = 56` above it, so a badge appearing on
  a step never moves the components below.
- Order (`orderComponents`): multi-node structures first, then lone cards, each by
  anchor: the lowest-addressed root of the component (a node nothing else in it points
  at), or its lowest address for a ring. A header struct keeps its address while nodes
  are linked in and out behind it, so components never swap places between steps.
- Packing (`packOffsets`): when every structure lays out as a tree (a forest, such as a
  union-find node table), structures sit side by side, top-aligned at y = 0, with lone
  cards in a two-column grid on their right. Otherwise structures stack downwards,
  left-aligned at x = 0, `COMPONENT_GAP = 72` px apart, and lone cards wrap in rows
  below them (at the widest structure, or at least four cards). No two component boxes
  intersect, so no edge of one structure can cross another.

**Cytoscape adapter** (`cyRenderer.ts`, `useGraphCanvas.ts`):

- `reconcile()` updates the live graph in one `cy.batch`: existing nodes and edges are
  updated in place, new ones are added at computed positions, and vanished ones are
  removed. Stepping never wipes the canvas or moves untouched nodes. A surviving
  element's data is written only when a value differs: Cytoscape restyles an element
  and fires `data` on every write, even of identical values.
- The layout reruns only when `structureKey` (node ids, card heights, and edge pairs
  with their slots, so a lone child moving from `left` to `right` moves sides),
  the strategy or the layout mode changes. Deterministic layouts are applied through
  Cytoscape's `preset` layout; dragged nodes stay pinned. `runLayout` returns a handle,
  and the hook stops the layout in flight before every new one (step, *Re-Layout*,
  unmount): its 220 ms animations never overlap the next layout's, and a stopped run
  never reports done, so it cannot frame the camera late.
- `GraphVisualizer` subscribes to the five frames around the cursor
  (`selectFrameNear(-2 … 2)`), not to the frames array, so a 40 ms streaming flush past
  that window re-renders nothing.
- `fitViewport()` frames all elements inside the canvas area left free by the toolbar,
  the legend in the bottom corner (when shown) and the badge allowance (padding 48, zoom 0.02–3, never zooming in past 1.15). Framing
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
  `tl-safety-leak-*` in orange, matching the audit's colours) and hazard badges for
  Locals rows (`data-hazard`). A leak's sentence names the allocation line and the
  holder, and says when the block was last proven reachable several steps earlier.
  `MemoryWarningBanner` overlays the bottom of the editor; clicking a warning reveals its
  line.
- **Leaked cards.** `graphModel.ts` maps `status: "leaked"` nodes to an orange card
  tagged `LEAKED` (`LEAKED · INDIRECT` for an indirect leak); the node inspector shows
  the allocation and loss lines, both click-to-jump, and the legend explains the tone.
  A block lost before the recording window opened (loss site line 0, step 0) reads
  *Lost before the recording window opened*, and like any site without a line it is not
  a link.
- **Heap strip and readout.** `heapProfile.ts` turns each frame's `heap` into a 12 px
  strip under the call-depth strip, sharing its x-scale and peak-preserving downsampling:
  live bytes in emerald, leaked bytes in orange, an orange tick per leak warning. The
  `HeapReadout` chip in `ExecutionBar` (`heapReadout.ts`) shows the live bytes and
  blocks, the peak, the leaked bytes, why the step gave no leak verdict (a compact label
  such as `inconclusive` inline, the full explanation in the tooltip), and on the last
  step of a completed run the exit split (still reachable, possibly lost, lost). A frame
  with `heap: null` (an upgraded v4 recording) reads "Heap not recorded". The chip sits in
  a slot whose width is fixed per breakpoint (192 px, 288 px from `md`, 400 px from `lg`)
  and truncates, and the step counter reserves every digit of the step count, so the
  timeline keeps the same geometry on every step while it is scrubbed; the timeline itself
  may shrink below its content (`min-w-0`), so narrow windows never push the bar past the
  viewport. A one-step recording draws both strips as flat bands across the timeline.
- **`auditModel.ts`** derives the verdict, leak categories, heap balance (allocs, frees,
  bytes in use at exit), diagnostics grouped by category, user-code locations, editor
  markers and the allocation-site rows (`heapSiteRows`, sorted by total bytes) from an
  `AuditResponse`. `AuditPanel` renders summary cards, the categorized diagnostics
  (`DiagnosticCard`) with clickable stack frames and auxiliary stacks (`StackTrace`), the
  *Allocation sites* table (`HeapSitesTable`, a row click reveals its line), and a
  drawer with the raw report. The editor draws audit markers only while it still holds
  the audited source.
- **`profileModel.ts`** derives the summary (total `Ir`, the user code's share, the user
  function with the most self `Ir`, simulated L1 and LL miss rates per memory reference
  when `cache` is set), sortable function and hot-line rows with their shares of the
  total (clamped to 100 %; a user function links to its first charged line), and
  `cpuHeat`. `ProfilePanel` runs the profile with the *Simulate cache* choice and shows
  the summary cards, the *Functions* and *Hot lines* tables (`useSort`: a header click
  sorts, a second one flips the order; `fallbackSort` sorts by *Self* while the chosen
  column is hidden, a redundant miss column or a call-graph column on an unreliable call
  graph, and a click is judged against the sort shown; *Hot lines* shows 50 rows until
  *Show all*, for the profile shown) and drawers for the program output and
  Callgrind's summary. Every cache figure says *Simulated*, and `CacheGeometryNote`
  shows only the geometry the backend reported, so the frontend holds no copy of it. A
  timed-out profile is marked *partial* and keeps its costs; a profile of a different
  source is marked *outdated*, and one run with other *Simulate cache* / *Resolve symbols
  before main* choices than those now set is marked *options changed*.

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
| safety (live use-after-free / out-of-bounds / leak) | whole-line background; glyph lane Center | `tl-safety-{uaf,oob,leak}-{line,glyph}` | Left | 30 |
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
- **Allocation heat.** The *Heat: Steps | Allocations | CPU* toggle swaps what the same strip
  shows: `allocationHeat()` levels each `heap_sites` row's total bytes on the same 1–5
  scale, mapping the audit's source name onto the buffer through the `FileMapper`. It is
  offered only for a non-stale audit of the code on screen that found sites, and never in
  the static demo; otherwise the *Allocations* button is disabled with its reason as a
  tooltip.
- **CPU heat.** *CPU* levels each user line's self cost in the profile's active metric
  (`Ir`, or a simulated miss counter) from a Callgrind profile on the same scale
  (`cpuHeat()`), with a tooltip such as `Line 9 · 3,024 Ir (0.8% of all) in by_rows`. It is offered for a non-stale profile with per-line costs, partial ones
  included (the button then carries a *partial* badge), and never in the static demo.
  `useHeatSources` decides what the strip shows (its `source` is the mode picked, or
  *Steps* when that report is missing or stale) and publishes
  each source's availability to `editorStore`, so editing the source or clearing the
  profile falls back to *Steps*.
- **Unreached blocks.** `codeBlocks.ts` finds function bodies and statement blocks from
  the `cLexer.ts` token stream: braces inside comments, string and char literals and
  directives never count, and neither do brace initializers, compound literals,
  struct / enum / union bodies or anything at file scope that is not a function body (a
  file-scope `{` opens a body only after a parameter list that follows a name, or the `)`
  of `T (*name(…))(…)`, so `Node g = (Node){ … };` is an initializer). A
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
  "schema_version": 6,                 // wire schema of every frame
  "created_at": "2026-12-06T09:05:03.000Z",
  "sources": [{ "name": "main.c", "code": "…" }],   // exactly one today; an array so multi-file needs no v2
  "stdin": null,
  "preset_id": "quicksort",            // null for the user's own program
  "trace_mode": "into",
  "window": null,                      // the RecordingWindow that produced it (Rerun repeats it)
  "status": "completed",               // completed | failed | cancelled
  "frames": [ /* ExecutionSnapshot, verbatim as received */ ],
  "terminal": { "event": "completed", "total_steps": 312, "exit_code": 0, "signal": null, "stdout_delta": null,
                "heap_exit": null, "window": null }
}
```

`parseRecording` (`api/recording.ts`) treats the file as untrusted and checks, in order:

1. the size (at most 64 MiB, measured before parsing, and checked on the `File` before it
   is read);
2. valid JSON (a truncated file fails here, never as a shorter trace);
3. `format`; then `version` (a newer integer version asks to update TraceLab, anything
   else is "not a TraceLab recording"); then `schema_version`: 6 is current, and older
   recordings are upgraded in memory by chained pure functions (`upgradeFrame`).
   v4 → v5 gives every frame `heap: null`, every node `allocation: null` and
   `leak: null`, every warning `allocation`, `leak_kind` and `last_reachable_step` set to
   null, and a `completed` terminal `heap_exit: null`; v5 → v6 gives every frame
   `window: null`, every non-null `heap` `lost_before_window_bytes: 0` and
   `lost_before_window_blocks: 0`, and a `completed` terminal `window: null`. Any other
   version asks to re-record from the source;
4. the envelope: a non-empty `sources` list of `{ name, code }`, `stdin` and `preset_id`
   strings or null, `trace_mode` and `status` from their enums, `created_at`, and
   `window`: missing or null, or a window with at least one bound whose `line` is at
   least 1 and whose optional `hit`, when present, is an integer in `1..1,000,000`
   (`MAX_WINDOW_HIT`) ("malformed (window)" otherwise);
5. at least one frame, and every frame's top-level shape: `event`, `schema_version`,
   integer `step` and `line`, `source_file`, a string `call_stack`, `arrays`, `graph`
   nodes and edges, `stack_frames` with `locals`, `hazards` and every caller's `depth`,
   `function`, `line`, `locals` and `hazards`, `value_origins`, `memory_warnings` and
   `stdout_delta`, and the logical projections (`logical_graph` and
   `graph.logical_graph`): missing (wire schemas before them), null, or `nodes` and
   `edges` lists with a boolean `is_forest`. The first fault names its step and field
   path, for example "Step 1 of this recording is malformed (stack_frames.callers[0].locals).";
6. the terminal event: null, or one of `completed` (integer `total_steps`, `exit_code`
   integer or null, `signal` and `stdout_delta` strings or null, `heap_exit` and `window`
   objects or null, after the legacy upgrade), `error` (string `error_type` and `detail`)
   or `compile_error` (string `stderr`), the first faulty field named
   ("malformed (terminal.stderr)"). Validating it here keeps a malformed terminal from
   crashing the import after the workspace was already replaced.

Unknown envelope keys are dropped, so additive fields need no version bump. Importing
(`features/recording/recordingIo.ts`) opens single-source recordings only, asks before it
ends a trace that started while the file was read, asks before it
replaces code the user wrote (not an untouched preset, not the same source), restores
the preset only when the recorded source is still that preset's code, clears the
breakpoints and calls `traceStore.load`. A refused file is reported in the failure
banner (amber, not retryable) and the loaded trace stays as it was. The static demo
([§5.10](#510-static-demo-mode)) reuses `parseRecording`, `importRecording` and
`traceStore.load` unchanged, fetching a bundled `.tracelab.json` instead of reading a file.
Both paths take the same claim (`beginImport`), so the last import started wins: a file
pick or a demo pick aborts the claim of the one still in flight, and each re-checks its
own after the read or the download before it touches the editor or the trace. A live
trace start (any entry into `connecting`: Run, Retry, the report's auto-run) drops the
claim too (`cancelImport`), so a slow read cannot replace that trace even after it
completes.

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
  `CToken`, so CRLF buffers and non-ASCII text need no conversion. A `\` before a CRLF
  continues a string or char literal in `lexC`, `cCursor` and `cDirectives` alike, and in
  `lexC` a block comment opened on a directive line runs past it (`#define N 2 /* … */`
  over two lines), while `/*` inside a directive's literal opens nothing. A block comment
  is one space (translation phase 3) in all three: one spanning lines neither ends a
  directive nor puts the next token at a line start (`int x; /* a⏎ b */ #x` is no
  directive).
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
  therefore reads as a declaration, which is harmless. An identifier followed by a grouped
  declarator `(*name)` or `(*name[N])` also starts one when `[` or `(` follows the group
  (`Node (*rows)[4]`, `Node (*fn)(int)`), so `free(*p);` stays a call.
- `;` always ends a declaration, an unmatched `}` ends it without consuming the brace, and
  the end of the input keeps the declarators parsed so far. `Node *n = malloc(` typed above
  `int z;` keeps `n` and loses `z`, because the unfinished statement runs to that `;`.
- Aggregates are keyed `struct Tag`, or `struct @L:C` (the position of the `{`) when
  anonymous, displayed `struct {…}`. An anonymous member with no declarator is flattened
  into its parent (C11), and nested tagged bodies are registered at file level.
- Scopes come from `braceSpans`, the brace classification that coverage dimming uses. A
  local is visible from the end of its name to the close of its innermost block, a
  parameter inside its function body, a global from its declarator to the end of the file,
  and a `for` header variable until the close of the loop body. When the body has no
  braces it ends at the first `;` at depth 0 or at the `}` of a braced nested statement
  (`for (…) for (…) { … }`), unless a `do`'s `while` follows that `}`, or `else` follows
  it while an `if` opened inside the loop body is still unmatched (`openIfs > 0`; the
  `else` of an `if` outside the loop does not continue it); an
  initializer's or compound literal's `}` never ends it. A parameter is placed at its
  declarator as the parser read it, so `item` in `f(struct item *item)` is the parameter,
  not the tag.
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
   to nothing. The condition of an `if`, `for`, `while` or `switch` before the receiver is
   not part of it (`if (n) (*p).`).
4. Otherwise, the ranked identifier list, sorted by `sortText = "<tier>-<rank>"`:

| Tier | Contents | Order |
| --- | --- | --- |
| 1 | Visible locals and parameters | Nearest declaration first |
| 2 | Globals, user functions, struct / union / enum tags, typedefs, enum constants, macros | By kind, then declaration order |
| 3 | C library symbols whose header is `#include`d | Alphabetical |
| 4 | C keywords and snippets | Alphabetical, a snippet before its same-named keyword |
| 5 | The other C library symbols, documented "Requires #include <h>" | Alphabetical |

A user symbol hides a library symbol of the same name, in completions, signature help and
hover. A typedef that renames its own tag (`typedef struct Tag {…} Tag;`) is listed once,
as the typedef, whose detail names the tag; a same-named typedef of another type
(`typedef struct Item *Item;`) keeps both entries. Every `detail` is the C type or signature, and a library `detail` starts with its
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
prototype), then a function-like macro, then a library function; a call through a member
(`ops->free(`, `s.printf(`) shows nothing, because it calls neither of those; past the last named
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
- `Escape` needs no code: Monaco consumes it while a widget is open. The app's own
  `Escape` layers (`useEscapeKey`: help notes, menus, the export dialog, the bit
  inspector, the inspector drawer) close one at a time, the most recently opened first.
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

1. take the import claim (`beginImport`), which aborts the previous download or file read;
2. `traceStore.reset()` and `workspaceStore.loadPreset(id)`, so the source shows at once;
3. `loading`;
4. on success, unless a newer pick superseded this one, `importRecording(recording, () =>
   true)` (the demo editor only ever holds an example, so nothing needs confirming) and
   `ready`;
5. a `RecordingError` that is still current goes to `traceStore.reportImportFailure`
   (the amber banner) and `failed`. An abort, or a refusal that arrives after a newer
   pick, is dropped; any other error is rethrown;
6. finally, unless a newer pick owns the store, a load still `loading` becomes `idle`
   (an imported file took over) or `failed` (an unexpected error escaped), so the status
   pill and the Run slot never stay stuck.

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
| *Memory audit* and *CPU & cache* tabs | `DemoBackendNotice` replaces `AuditPanel` and `ProfilePanel`, so no audit or profile request can be made; the *Allocations* and *CPU* heat buttons are disabled with the demo's reason |

The header shows a *Static demo* badge linking to the Quickstart, and the status pill
reads `Loading recording…`, then `Replay · N steps`. Stepping, breakpoints, the
visualizers, the inspector, Export and Import are unchanged. All demo copy lives in
`features/demo/demoCopy.ts`.

### 5.11 Analysis report export

*Export report* in the top bar turns the session into one document, built entirely in
the browser: no backend endpoint, no new wire field (schema v6 is unchanged) and no new
dependency. `features/report/` has four layers, each importing only the ones before it:

| Layer | Role |
| --- | --- |
| `model/` | Pure. `sectionStatus` judges each section from a store snapshot; `buildReport` turns a `ReportInput` (workspace, trace frames and terminal event, audit and profile results with their sources) and the dialog's choices into `ReportData` |
| `format/` | Pure. `ReportData` → a string or bytes per format; `renderReport` picks one and names the file `tracelab-report-<stem>-<UTC stamp>.<ext>` |
| `run/` | `runMissing` drives the existing stores; `deliver` downloads (`lib/download.ts`) or prints |
| `ui/` | `ExportReportButton` (in `ExecutionBar`, next to `RecordingMenu`) and the dialog, loaded with `React.lazy` so the formatters stay out of the main chunk |

**Section status.** *Source* is always ready. The trace is *Outdated* when the last
request's code, stdin, trace mode or recording window differs from the workspace and the
granularity menu, a live trace included (the export replaces it rather than waiting for
it); a trace that ended in an error event after recording frames (`StepLimitExceeded`, for
example), a cancelled trace, a completed run whose window's start was never reached (no
frames, still reported, with zero steps) and one that ended before the requested stop
are *Partial* (the outcome names `stop_line` only once the stop is reached, so the missed
stop is read from the request); a compile, connection or schema failure without frames
is *Failed*. The audit is *Outdated* when `isStale`, *Partial* on `status: "timeout"` or
on a `completed` audit whose report was cut off (the backend then sets `detail`;
`auditPartial` in `audit/auditModel.ts` is the one test the dialog, the auto-run, the
report analytics and SARIF share). The
profile is also *Outdated* when the dialog's *Simulate cache* differs from
`result.cache !== null` or *Resolve symbols before `main`* from `result.bind_now`; its
options start from a fresh profile's own options, else from `profileViewStore`. In the
static demo the audit and profile are *Needs backend* and a loaded recording is *Ready*.

**Auto-run.** `runMissing(plan, stores, signal, onProgress)` runs the checked sections
that are outdated, missing, failed or already running, always in the order trace →
audit → profile, with progress `i/n Running …`. Every step sends the code and stdin
captured when the button was pressed, and `collectInput(captured)` checks each result
against that same program, so an edit made while the runs are in flight cannot mix two
programs in one report: a result produced from another source is left out and named
(*Produced from a different source*). An audit or profile already in flight for the same
program (the on-demand store exposes its `pending` source) is awaited, not restarted; so
is a trace whose request has the same program, trace mode and recording window.
The profile step writes its two options to `profileViewStore` first, so the *CPU &
cache* tab shows how it ran. A failed step does not stop the next one. *Cancel* aborts
the signal: the running store's own `cancel()` reaps its request or socket, every planned
step it never reached is marked `cancelled` (`skipped` stays only on steps outside the
plan, whose sections were already ready), and the finished sections stay exportable
through *Export remaining sections*.
That button is offered only when something can still be exported: not after the export
itself failed, not when every checked section failed, and not in SARIF once the audit
failed; the dialog says why instead. One export runs at a time (a double click exports
once), and nothing is downloaded or printed after the dialog has closed.

**Dialog behaviour.** The dialog is modal for the keyboard as well: focus moves into it
when it opens, Tab and Shift+Tab cycle through its controls, and focus returns to the
*Export report* button when it closes (`useModalFocus`). The debugger shortcuts
(`useGlobalShortcuts`) do nothing while an `aria-modal` dialog is open, so `Ctrl+Enter`
cannot start a trace behind an export that owns the stores. Escape closes an open help
note first and the dialog on the next press. An appendix is offered only while a section
it draws on is selected (the full tables need *CPU & cache*, the stack traces the
*Memory audit*, the raw logs any run section). Unchecking the audit while SARIF is
selected switches the format to PDF, the one the dialog then shows, so checking the
audit again does not bring SARIF back unasked.

**Report content.** `ReportData` holds the metadata (timestamp, `__TRACELAB_VERSION__`
injected by `vite.config.ts` from `package.json`, the source's SHA-256 from
`crypto.subtle` (or, where the page is not a secure context and Web Crypto has no
`subtle`, as on plain HTTP from a host other than localhost, the dependency-free
`model/sha256.ts`), and `COMPILE_FLAGS`, whose parity with the backend's `gcc_flags` a test
checks by reading `config.py`), an executive summary, and one section per analysis:

- *Trace*: heap series (live and leaked bytes per stop, downsampled to at most 600
  points keeping each run's highest stop; every stop kept for the CSV), allocator
  statistics from the last `HeapStats` (the largest block is the largest tracked
  allocation seen, never inferred), and *Recorded-stop coverage*: the code lines strictly
  inside a function body (by `lexC` + `codeBlocks`, lines holding only braces excluded)
  that a stop in the buffer reached, with untouched lines merged into ranges and a
  caveat for step-over mode, a window or a partial trace.
- *Audit*: verdict, leak breakdown, findings by kind (records and occurrences), each
  finding at its user line with its whole stack and auxiliary stacks, allocation sites.
- *Profile*: user / library instruction share, your functions and hot lines (top 25,
  each line with its source text), the nine event counters, the read/write ratio and the
  I1 (`I1mr / Ir`), D1 (`(D1mr + D1mw) / (Dr + Dw)`) and LL
  (`(ILmr + DLmr + DLmw) / (Ir + Dr + Dw)`) miss rates. Cache figures exist only when the
  backend simulated a cache, always labelled *Simulated* with the geometry from
  `result.cache`. With `call_graph_reliable: false` calls, `Ir / call` and inclusive
  costs are left out and the arm64 notice is shown.

**Formats.** HTML, Markdown and LaTeX render one format-neutral block list
(`format/blocks.ts`, `sectionBlocks.ts`), so they state the same facts in the same
order. HTML is a standalone A4 print document with inline SVG charts, inline styles, a
`Content-Security-Policy` of `default-src 'none'; style-src 'unsafe-inline'; img-src data:` and no script. PDF prints that document
from a hidden `<iframe srcdoc>` sandboxed with `allow-same-origin allow-modals` and
without `allow-scripts`, then removes it on `afterprint` (or after 60 s); a frame that has
not loaded within 30 s is removed and the print rejected; because the
SHA-256 is computed asynchronously, the dialog always offers *Print / Save PDF* as a
fresh click; a re-print that fails is shown in the dialog (*Printing failed: …*) with
the button kept for another try. A retry clears the last error at once, and clicks while
a print is pending open no second dialog. LaTeX targets pdflatex (`booktabs`, `longtable`, `listings`, `xcolor`,
`hyperref`, `\tl…` summary macros). CSV is a stored ZIP (CRC-32 writer in `format/zip.ts`)
of tidy tables, `heap_sites.csv` among them (the audit's allocation sites with raw byte
and block counts); simulated miss counts carry `_simulated` in their names. JSON is
`{ format: "tracelab.report", report_version: 1, schema_version: 6, … , raw }` without
trace frames (a recording is the format for those). SARIF 2.1.0 has one rule per Memcheck
kind and one result per record (`error` for memory errors and definite leaks, `warning`
for indirect and possible leaks, `note` for still reachable), located through the
`FileMapper` seam under `uriBaseId: "SRCROOT"`, with the whole stack in `stacks`. Its
invocation is `executionSuccessful` only for a whole completed audit; a partial one adds
its reason as a `warning` in `toolExecutionNotifications`. The heap chart marks the
peak with a dot only when a recorded stop held it live (`HeapSeries.peak.atStop`);
otherwise it draws the peak's level as a dashed line, and the *Allocator statistics*
table says *(between recorded stops)* instead of a step. A later stop holding the same
bytes puts the peak back on the curve at that stop. The scale's top is the peak, so the
dot or dashed level always lies on the plot's top edge; the chart's header therefore
stacks two bands above that edge, the legend and then the *Peak* label, so neither can
meet the curve whatever its shape. The label grows rightwards from a peak in the left
half and leftwards from one in the right half, inside the plot's width. The end step
ticks align to the plot's edges and the left margin grows with the widest byte tick, so
everything stays inside the `viewBox` that the printed page scales.
Escaping per format is described in [security.md §8](security.md#8-api-surface).

## 6. Testing strategy

| Layer | Tooling | What it covers |
| --- | --- | --- |
| Backend unit | `pytest -m "not integration"` | Parsers (MI values, `ptype`, declarations, scopes, memory accesses, Valgrind XML and text, Callgrind and xtree reports captured from real runs), the allocator journal ABI and reader (uncommitted records, overflow, lost bits, corrupt headers and records), the line table, the shim's link flags and lazy build, heap ledger, accounting, pinning and hidden roots, pure reachability and leak kinds, the leak detector over fake sessions (budget, gates, suspects, attribution), address windows, frame inspector and graph semantics with fakes |
| Backend integration | `pytest -m integration`, real gcc, gdb and valgrind | C fixtures traced end to end: the showcase (every visualizer, no warning, clean Memcheck), AVL rotations (speed, NULL guards), Dijkstra, DSU array and node table, DP and `int **` matrices, lists, quicksort, `<math.h>` calls linked against libm, out-parameters, out-of-bounds, leaks, use-after-free, segfault, infinite loop, stdin; live leaks and heap counters (`leak_patterns.c` in both modes, `untracked_tables.c`, `one_line_helpers.c`, `one_line_repeat.c`, the AVL trace sending no memory read); the allocator shim against real binaries (every wrapped call, programs that define one themselves, cross-thread ordering, overflow, constructors, forks, a signal after every instruction of a wrapper), live pointers against real tcache metadata (`live_cursors.c`, `packed_links.c`, `hidden_free.c`, `tcache_lookalike.c`), the shim learning a different tcache key in every process, typedefs around a struct (`struct_typedef_shapes.c`), declarators in parentheses (`parenthesised_declarators.c`), a callback that hands a block on through pointers (`library_callback_through_pointers.c`), and the `journal_*.c` fixtures traced end to end (`strdup`, `getline`, `asprintf`, `realpath`, stdio-only programs, library-retained and computed arguments, threads, `over` mode helpers, exact out-of-bounds on journaled sizes, journal overflow, deterministic uninitialised stack bytes); the in-GDB extension (handshake, frames and crawl parity with the MI paths, typed decoding of real DWARF, an embedded `.debug_gdb_scripts` that never runs) and the journal lap spill; recording windows (`window_*.c`: the opening at the requested hit with the heap before it, parity with the unwindowed trace from the opening, a start never reached, retention and threads before the window, many journal laps spilled before it, an endless loop before it timing out, cancellation during the fast-forward, pre-window blocks in caller temporaries, a stop deep in a recursion or inside a `qsort` callback, a tail that exits); Memcheck aux stacks and heap sites; Callgrind profiles (`profile_*.c`: exact recursion and mutual-recursion costs, determinism, simulated row-major against column-major misses, a timeout with its partial profile and one with none, a crash, stdin, no workspace path on the wire) |
| API | FastAPI `TestClient`, fake engines and auditors, plus real-toolchain API tests | Protocol, close codes, origin policy, body limits, registry, schema export, window validation before a slot is claimed and cancellation during a fast-forward |
| Frontend | Vitest, jsdom, Testing Library | Every pure model, including the C IntelliSense engine over inline C sources; Monaco adapters against a real jsdom editor; stores with fake sockets and timers; components, with demo-mode variants in `*.demo.test.tsx` files that mock `lib/demoMode`; fixtures recorded from real preset traces, Memcheck audits and Callgrind profiles (`src/test/fixtures/*.json`, `make audit-fixtures`, `make profile-fixtures`); the committed demo recordings (strict parse, freshness against each preset, size budget) |
| Contracts | `make contracts-check` | Generated TypeScript matches the Pydantic models |
| Container | `make docker-test`, `make docker-smoke` | Integration tests under the runtime sandbox flags; a booted stack checked for UI assets, a full AVL trace, deterministic addresses, a live leak with its exit report, a `strdup` block tracked through the prebuilt journal shim, a recording window with its leak and tail exit report, a fast-forward over 400,000 journaled events, the GDB extension (handshake, read-only to the service user, embedded auto-load scripts never run), an audit with aux stacks and heap sites, Callgrind profiles (recursion costs, the simulated geometry, row-major against column-major misses, no lazy-binding rows with `bind_now`, no sandbox path), hardening and leftover processes |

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
