# TraceLab

**A deterministic, DWARF-driven C execution and memory visualizer.**

TraceLab compiles a C program with full debug information (`-g3 -O0`), runs it under
GDB/MI one source line at a time, and shows what happens in memory at every step:
stack arrays and 2D matrices with their live index cursors, heap structs as memory
cards, the pointers between them, and the mathematical graph (trees, union-find
forests, adjacency lists) the pointers encode. Use-after-free and out-of-bounds
accesses are flagged on the line that commits them. An on-demand Valgrind Memcheck
audit sorts leaks into categories and reports invalid reads and writes with stack
traces, and an on-demand Valgrind Callgrind profile counts the exact instructions each
function and line executes, optionally on a simulated cache.

Struct names, field names and variable names are never hardcoded. Types, pointer
relationships, array lengths, subscript cursors and graph shapes are all inferred from
DWARF metadata, C syntax and the pointer topology seen at run time. A program that calls
its tree node `struct Banana { struct Banana *l, *r; }` is drawn as a tree, just like
one that calls it `AVLNode`.

---

## Contents

- [Highlights](#highlights)
- [Live static demo](#live-static-demo)
- [Architecture at a glance](#architecture-at-a-glance)
- [Quickstart](#quickstart)
- [Using TraceLab](#using-tracelab)
- [Real-time memory hazard diagnostics](#real-time-memory-hazard-diagnostics)
- [Keyboard shortcuts](#keyboard-shortcuts)
- [Security model](#security-model)
- [Development](#development)
- [Configuration](#configuration)
- [Known limits](#known-limits)
- [Further reading](#further-reading)

## Highlights

- **Fast step-by-step tracing.** The GDB/MI transport is a custom non-blocking pipe
  with tokenized commands and batched expression evaluation, and a small Python
  extension running inside GDB reads every frame's variables and the pointer graph in
  one command each. A 24-node AVL insertion trace (about 2,500 recorded stops) takes
  about 4.5 seconds; the test suite fails it past 20 seconds (25 on CI or under
  coverage), far below the minutes a per-step sleep costs.
- **Recording windows.** Record only the part of a run you care about: the program runs
  natively to the *n*-th hit of a start line, records from there, and after the *n*-th
  hit of a stop line finishes natively. Heap counters stay exact across the skipped
  part (allocations made before the window are replayed as *before the window*), leak
  verdicts never blame a line for a loss nobody saw, and the exit heap report is still
  produced.
- **Step into or over.** In `into` mode, library frames (`malloc`, `printf`, glibc
  internals, system headers) are left automatically with `-exec-finish`, so only your
  code is recorded. A call left on a line after another call returns (`use(make())`) is
  still stepped into.
- **Scope-aware locals.** A variable is only shown once its declaration has run and
  while execution is inside its `{ ... }` block. GDB itself lists every local from the
  function prologue on, garbage values included.
- **Heap lifecycle.** Each block moves through `ALLOCATED`, then `FREED` (still drawn
  with `[FREED]`, or `[FREED · DANGLING]` while something points at it), then `PURGED`.
  Blocks released through glibc's tcache are detected from allocator metadata.
- **Live leak detection.** The step that drops the last reference to a heap block raises
  an orange `Memory leak` warning on that exact line (a discarded return value is blamed
  on the caller's call line), naming where the block was allocated and who held it last.
  The lost block stays on the canvas as a `[LEAKED]` card, and blocks reachable only from
  it are tagged `indirect`. A block kept alive only by a global, a function-scope
  `static` or an interior pointer is never reported.
- **Exact heap accounting.** The traced binary is linked with a tiny allocator journal:
  every `malloc` / `calloc` / `realloc` / `free` your code makes, plus `strdup`,
  `getline`, `asprintf` and `realpath`, is recorded with its exact requested size and
  call-site line, whether it runs in a stepped line, a stepped-over helper, a one-line
  loop or a library callback. libc's own buffers (`printf`, `fopen`) are never counted.
  Every step carries the tracked live bytes, the peak, the leaked bytes and the
  alloc/free totals: a heap readout in the execution bar and a heap track
  under the timeline (live in emerald, leaked in orange, a tick per leak). When `main`
  returns, the run ends with a Memcheck-style split: still reachable, possibly lost, lost.
- **Two graph views.**
  - *Physical memory*: SVG struct cards with one row per field, `⏚ NULL` ground
    symbols and floating pointer badges (`head ↓`).
  - *Logical graph*: the projected `G = (V, E)`, with edges labelled by real field
    names.
- **Topology-adaptive layouts.** Trees and forests get a tidy hierarchical layout,
  DAGs a layered (longest-path) one, linked lists lanes, circular lists a ring, and
  cyclic meshes a force-directed layout with an anti-overlap guard. A split button
  overrides the choice. Independent structures (a graph and its BFS queue, a list
  and a detached freed card) are laid out one by one and packed into separate
  boxes, so their edges never cross.
- **Arrays and matrices.** Bars or cells for 1D arrays, heap buffers
  (`int *v = malloc(sizeof *v * n)`, `calloc`, `realloc`), `int dp[R][C]` and `int **`
  matrices, struct arrays, and buffers owned by structs. A heap buffer's length is the
  allocated size divided by its element size, so it follows `realloc` and does not
  depend on how the size is spelled. Index cursors appear only where the source proves
  the variable is used as a subscript of that array.
- **Time travel.** The whole run is recorded, so step back, scrub the timeline, inspect
  a caller frame, or replay at any speed without re-running the program.
- **Breakpoints over the recording.** Click the gutter (or press `F9`) to set
  breakpoints, then continue, reverse continue or run to the cursor through the recorded
  trace. A breakpoint in a recursive function stops once per activation, and breakpoints
  follow their statements while you edit. Hits are ticked on the timeline.
- **Execution, allocation and CPU heatmaps, unreached blocks.** A gutter strip shows how
  often each line has run up to the current step; the *Heat: Steps | Allocations | CPU*
  toggle swaps it for the heap bytes a Memcheck audit of the code on screen charged to
  each line, or the instructions a Callgrind profile of it counted on each line.
  Blocks with no recorded stop are dimmed once the run has finished.
- **Inline and hover values.** The active line ends with the values it reads
  (`arr[j] = 43 · j = 2 · pivot = 19`), and hovering a variable shows its value in the
  frame that runs that function, including a caller picked in the call stack.
- **C IntelliSense, offline.** While you edit, the editor completes struct members after
  `.` and `->` (through typedefs and forward declarations), the locals and parameters in
  scope, your functions, types, macros and enum constants, 447 C library symbols across 16
  headers (ISO C99/C11, POSIX `<strings.h>` and common POSIX string and I/O extensions
  such as `strdup` and `getline`; those whose header is not included rank last and name
  it), keywords, snippets, preprocessor directives and standard headers. Inside a call it
  shows the signature with the current parameter highlighted, and hovering a name that has
  no runtime value shows its declaration. Everything is computed in the browser from your
  source.
- **Bit inspector.** Click a numeric local to see its two's complement bits at 8, 16, 32
  or 64 bits, or its IEEE 754 sign, exponent and fraction as a float or double, with the
  exact decimal value stored.
- **Export and import recordings.** Save a trace as a versioned `.tracelab.json` file and
  replay it later without the backend. Imports are validated strictly, and a refused file
  leaves the loaded trace untouched.
- **Valgrind Memcheck audit.** One click gives leak categories (definitely, indirectly
  or possibly lost, still reachable), invalid reads and writes, editor markers,
  click-to-jump stack frames (including the *alloc'd at* / *free'd at* stacks of each
  error) and an *Allocation sites* table of the heap cost per source line.
- **Callgrind CPU profile.** One click counts the exact instructions (`Ir`) every
  function and source line executed, repeatable run after run: a sortable *Functions*
  table (self and inclusive cost, recursion counted once) and a *Hot lines* table, both
  jumping to the editor. *Simulate cache* adds L1 and last-level miss counts from a cache
  of fixed geometry (32 KiB 8-way L1s, 8 MiB 16-way LL, 64 B lines), always labelled
  *simulated*: it is not your CPU's cache, so row-major and column-major traversals of a
  matrix compare the same everywhere. *Resolve symbols before `main`* (on by default)
  runs the program with `LD_BIND_NOW=1`, so the dynamic loader's lazy binding
  (`_dl_runtime_resolve`, `_dl_fixup`) stays out of a small program's profile; turn it
  off to study PLT/GOT lazy binding.
- **One-click analysis report.** *Export report* assembles the source, the execution
  trace, the Memcheck audit and the Callgrind profile into one document: an executive
  summary, methodology and reproducibility facts (timestamp, version, SHA-256 of the
  source, compiler flags, trace mode and window, `LD_BIND_NOW`, the simulated cache
  geometry), a heap chart, allocator statistics, recorded-stop coverage, the leak
  breakdown, findings and allocation sites, and the CPU & cache tables, with optional
  appendices. Missing or outdated analyses run first, one after another. The report is
  built in the browser and saved as PDF (through the print dialog), HTML, LaTeX,
  Markdown, CSV, JSON or SARIF 2.1.0.
- **Hardened by default.** Programs run in a non-root, read-only container with no
  capabilities, a custom seccomp profile, `prlimit` resource caps, and a bounded
  session registry. See [docs/security.md](docs/security.md).

## Live static demo

[![Pages](https://github.com/mihaitmg/TraceLab/actions/workflows/pages.yml/badge.svg)](https://github.com/mihaitmg/TraceLab/actions/workflows/pages.yml)

**[mihaitmg.github.io/TraceLab](https://mihaitmg.github.io/TraceLab/)** replays every
preset in your browser, with no install and no backend. It opens on *Full showcase
(graph, heap, DP)*, a route planner that builds an adjacency-list graph on the heap,
runs a BFS over a linked queue whose nodes it frees, fills a Bellman-Ford DP matrix,
prints the route recursively and frees every block.

Each example is a recording of a real trace, made by the TraceLab engine
(`make demo-recordings`) and committed with the source, so the demo shows exactly what
a local run shows:

- **Works in the demo:** stepping, play and pause, the timeline, breakpoints (`F9`,
  `F5`, `Shift+F5`, `Ctrl+F10`), the call stack and caller frames, *Arrays & matrices*,
  *Pointers & graph* (both views, layout overrides, the node inspector), locals and the
  bit inspector, live memory-safety warnings, the heatmap and dimmed unreached blocks,
  inline and hover values, *Export* / *Import recording*, and *Export report* (trace
  sections only).
- **Needs the backend:** editing and running your own C, changing stdin, the trace
  granularity or the recording window, the Valgrind *Memory audit* and the Callgrind
  *CPU & cache* profile. In the demo these controls are disabled
  and explain why; the *Static demo* badge links to the [Quickstart](#quickstart).

The page is a static bundle: it makes no request beyond its own files, and a recording
goes through the same strict parser as an imported file.

## Architecture at a glance

```mermaid
flowchart LR
  subgraph Browser["Browser · React + TypeScript"]
    Editor["Monaco editor"] --> Store["zustand stores<br/>(trace, audit, profile, workspace)"]
    Store --> Arrays["Array & matrix view"]
    Store --> Graph["Cytoscape graph view"]
    Store --> Audit["Memory audit view"]
    Store --> Profile["CPU & cache view"]
  end
  subgraph Server["Backend · Python 3.12 + FastAPI"]
    WS["WS /ws/trace"] --> Engine["TraceEngine"]
    Engine --> GDB["GDB/MI session<br/>stepper · in-GDB extension · DWARF"]
    Engine --> Inspect["Inspection passes<br/>arrays · heap crawl · logical graph · memory safety"]
    HTTP["POST /api/audit"] --> VG["Valgrind Memcheck runner"]
    HTTPP["POST /api/profile"] --> CG["Valgrind Callgrind runner"]
  end
  Store -- "start request" --> WS
  WS -- "v6 snapshots" --> Store
  Audit -- "audit request" --> HTTP
  Profile -- "profile request" --> HTTPP
```

| Layer | Technology | Responsibility |
| --- | --- | --- |
| Sandbox | gcc, `prlimit`, per-session tmpfs directories | Compile with `-g3 -O0 -no-pie` and link libm (`-lm`), cap every child process, clean up deterministically |
| Debugger | GDB/MI 3 over a custom non-blocking transport, plus a Python extension inside GDB that only reads (except the journal spill) | Tokenized, batched commands; frames and the pointer graph read in one command each; recording windows run natively; never changes the selected frame away from frame 0 |
| Analysis | Pure-Python C lexical analyzers | Declarations, block scopes, subscript cursors, matrix accesses, buffer bounds, memory accesses |
| Inspection | DWARF type resolver and heap ledger | Classify variables, read arrays, crawl the pointer graph, project the logical graph |
| Audit | Valgrind Memcheck (one run, XML and xtree output) | Leak categories, invalid accesses, a human-readable report |
| Profile | Valgrind Callgrind (one run, optional fixed-geometry cache simulation) | Exact `Ir` per function and per line, simulated cache misses |
| API | FastAPI, uvicorn, Pydantic v2 | WebSocket trace stream, audit and profile endpoints, JSON Schema export |
| Frontend | React 19, TypeScript, Vite, Tailwind v4, zustand, Monaco, Cytoscape.js | Recording and time travel, visualizers, audit and profile UI |

The wire contract is defined once, as Pydantic models. The frontend's TypeScript types
are generated from them, and CI fails when the generated file drifts. The full design
is in [docs/architecture.md](docs/architecture.md).

## Quickstart

```bash
git clone https://github.com/mihaitmg/TraceLab.git tracelab
cd tracelab
```

### Option 1: Docker (recommended, any OS)

You need Docker with the Compose plugin: Docker Engine on Linux, Docker Desktop on
macOS, or Docker Desktop with the WSL2 backend on Windows (run `make` from WSL).

```bash
make docker-run     # build tracelab:latest and start the hardened container
                    # → http://localhost:8080
make docker-stop    # stop and remove it
```

The port is bound to `127.0.0.1` only. Use another port with
`make docker-run TRACELAB_PORT=18080`. On a small Docker Desktop VM, lower the resource
caps: `TRACELAB_CPUS=1 TRACELAB_MEMORY=1g make docker-run`.

The image builds natively for `linux/amd64` and `linux/arm64`, Apple Silicon included.
It must run on the CPU architecture it was built for. GDB needs `ptrace`, which CPU
emulation (QEMU, Rosetta) does not provide, so the container refuses to start under
emulation and tells you why.

### Option 2: Local development (`make dev`, Linux)

Requirements: `uv`, Node.js 24 or newer with `npm`, and, for tracing and audits, `gcc`, `gdb`,
`valgrind` and `prlimit` (from `util-linux`). GDB must be 13 or newer and built with
Python (`gdb.MICommand`), as distribution packages are: every trace loads TraceLab's GDB
extension, and `make dev` checks for it. Installing `libc6-dbg` (Debian/Ubuntu) lets the
stepper recognize glibc frames.

```bash
make dev            # backend on :8080 (auto-reload) + Vite on :5173
                    # → http://localhost:5173 ; Ctrl+C stops both servers
```

`make dev` checks the toolchain, syncs the backend environment, and installs frontend
packages when `node_modules` is missing or older than the lockfile. Per-session
workspaces go to `/tmp/tracelab-workspace` (override with `TRACELAB_WORKSPACE_ROOT`).
`DEV_BACKEND_PORT` moves the backend. On macOS and Windows, use Docker instead:
GDB tracing and Valgrind need a Linux kernel.

### Option 3: Portable offline archive (`make docker-save`)

This packages the image, `compose.yaml` and the seccomp profile into one archive that
runs on another machine without network access or a source checkout.

```bash
make docker-save                              # → dist/tracelab-portable.tar.gz (this machine's CPU)
make docker-save DOCKER_PLATFORM=linux/arm64  # for Apple Silicon or other arm64 hosts
```

Build the archive on Linux or macOS (on Windows, from WSL2). Run it on any Docker host
with the same CPU architecture: Linux, macOS (Docker Desktop) or Windows (Docker Desktop
with WSL2). The commands are the same in bash, zsh and PowerShell, because Windows 10
and later ship `tar`:

```bash
tar -xzf tracelab-portable.tar.gz
cd tracelab-portable
docker load -i tracelab-image.tar
docker compose up -d --wait        # → http://localhost:8080
docker compose down                # stop it
```

Settings live in the bundled `.env` (`TRACELAB_PORT`, `TRACELAB_CPUS`,
`TRACELAB_MEMORY`, `TRACELAB_MAX_CONCURRENT_SESSIONS`), and the shell environment
overrides them. Keep the `seccomp/` folder next to `compose.yaml`. The bundled
`README.txt` records the image's platform and build date.

## Using TraceLab

1. **Pick a preset or write C.** The preset menu opens with *Full showcase (graph, heap,
   DP)*, which exercises every visualizer in one program, then holds an AVL tree with
   rotations, Dijkstra on adjacency lists, union-find (parent array and node table), quicksort,
   binary search, a min-path matrix DP, an `int **` matrix, doubly and circular linked
   lists, and a leak with a use-after-free. Your source and stdin are kept in browser
   local storage. While you write, the editor suggests members, the names in scope, C
   library functions, snippets and headers, and shows the signature of the call you are
   typing.
2. **Run** (`Ctrl+Enter`). Choose the granularity first: *into* records every line of
   every user function, *over* records each call as one step. Program input goes in the
   I/O drawer. Snapshots stream in while the program runs. The editor is read-only
   while a trace is loaded; *Edit source* unlocks it and clears the trace. To record
   only part of a long run, open *Window* next to the granularity menu and set a start
   line, a stop line, or both, each with the hit to wait for (the *caret* button fills
   in the editor's caret line, and the popover keeps what you typed while you click in
   the editor to move the caret); hits count from the program's start, and a loop header
   is hit once, on entering the loop. The timeline marks the parts that ran natively and
   the heap readout adds what was lost before the window. The window is kept with your
   source, follows your edits like breakpoints, and is saved in exported recordings.
3. **Step through the recording.** Step over, into and out work on the recorded call
   depth, and you can step back, play and pause at 40–1500 ms per step, or drag the
   timeline. Breakpoints set in the gutter drive *Continue*, *Reverse continue* and *Run
   to cursor*. Clicking a frame in the *Call stack* panel shows that caller's locals and
   arrays, and clicking a numeric local opens its bits. *Export recording* saves the
   trace and *Import recording* loads one back (it replaces the editor's code after
   asking).
4. **Read the visualizers.**
   - *Arrays & matrices*: bars or cells, proven index cursors, the slot a value was
     loaded from (a quicksort pivot, for example), cells changed since the previous
     step, and the `[row][col]` cell being accessed.
   - *Pointers & graph*: switch between the physical memory cards and the logical
     graph. *Re-Layout / Center* re-frames the canvas, and its dropdown overrides the
     automatic layout (Auto, Hierarchical, Organic, Circular).
   - *Memory audit*: runs Valgrind Memcheck on the current source and stdin. It shows a
     verdict, leak categories, the heap balance, the allocation sites table and
     diagnostics grouped by kind, each with its stack and its auxiliary stacks. Clicking
     a frame or a site jumps to that line in the editor.
   - *CPU & cache*: runs Valgrind Callgrind on the current source and stdin. Two run
     options apply to the next run: *Simulate cache* and *Resolve symbols before `main`*
     (`LD_BIND_NOW=1`, on by default); changing them does not mark the current profile
     outdated, but the header says *options changed* until a run uses them. The report shows the instructions executed (and your code's share), the
     hot function, a bar of where the cost went (the top user functions, the rest of
     your code, library code; click a function to jump to it), and, with *Simulate
     cache*, the simulated L1 and LL miss rates, the reference mix (`Ir` / `Dr` / `Dw`)
     and L1 / LL hit-vs-miss bars, with the geometry the backend simulated. A filter
     bar sets the *Scope* (*Your code* by default, or *All* with library code; the
     start-up frames above `main` stay at the bottom, dimmed), a *Min share* (0.5% by
     default; *Show all* resets it and lists every hot line past the first 50) and the *active metric* (*Instructions*, or on a
     cache run *Data accesses*, *L1 misses*, *LL misses*), which drives the bars, the
     default sort of both tables and the editor's *CPU* heat. The *Functions* table adds
     *Ir / call*; the *Hot lines* table shows each line's code as it was when profiled.
     Every option has an ⓘ note explaining it. A run stopped by the timeout keeps the
     costs counted so far and is marked *partial*. Clicking a function or a line jumps
     to it; the editor's *CPU* heat draws the per-line costs until the source changes.
5. **Export a report.** *Export report* (top bar, next to the recording buttons) opens a
   dialog that lists the sections with a status: *Ready*, *Partial*, *Outdated — will
   re-run*, *Not run — will run*, *Running…*, *Failed* or, in the static demo, *Needs
   backend*. Check the sections and appendices you want (full function and line tables
   including libc, complete Memcheck stack traces, raw program output and Valgrind
   logs), pick a format and press *Export*, or *Run missing & Export* when something
   has to run first. The runs go trace → audit → profile with progress (`1/3 Running
   execution trace…`) and a working *Cancel*; each run's result also appears in its
   tab. Every run uses the source and stdin you had when you pressed the button. A run
   that fails is listed, and *Export remaining sections* exports the rest with the gap
   named in the report (when nothing is left, for SARIF without its audit for example,
   the dialog says so instead). After *Cancel*, every run that had not started yet is
   listed as cancelled too. A Memcheck audit that timed out or whose report was cut off
   is *Partial*, and its SARIF run says so (`executionSuccessful: false`). A trace whose recording window never opened is kept as
   *Partial* with zero steps. Re-running an outdated trace replaces the loaded replay.
   Reports export over plain HTTP too, not only from `localhost` or HTTPS.

   | Format | File | Contents |
   | --- | --- | --- |
   | PDF | (print dialog) | The HTML document, printed from a hidden frame; choose *Save as PDF* |
   | HTML | `.html` | Standalone page with inline SVG charts; no scripts, nothing loaded from the network |
   | LaTeX | `.tex` | `article` for pdflatex: `booktabs`/`longtable` tables, `listings` code, `\tl…` macros for the headline figures (`\tlTotalIr`, `\tlLeakedBytes`, …) |
   | Markdown | `.md` | GitHub-flavoured Markdown; charts as data tables |
   | CSV | `.csv.zip` | Tidy tables, one schema per file: `summary.csv`, `functions.csv`, `hot_lines.csv`, `heap_series.csv`, `audit_findings.csv`, `leaks.csv`, `heap_sites.csv` |
   | JSON | `.json` | `tracelab.report` v1: every derived figure plus the raw audit and profile responses |
   | SARIF | `.sarif.json` | SARIF 2.1.0 of the Memcheck findings, one rule per kind (needs the audit section) |

   Coverage is labelled *Recorded-stop coverage*: the share of code lines inside
   function bodies that a recorded stop reached, not branch coverage, with a caveat in
   step-over mode, with a window, or for a partial trace. Every cache figure is labelled
   *Simulated*.

## Real-time memory hazard diagnostics

During a trace, every memory access on the line about to run is judged against the
heap and bounds state it will actually see. The verdict arrives with the next step:

| Signal | Meaning | Where it shows |
| --- | --- | --- |
| **Use-after-free** (error) | A dereference (`p->f`, `*p`, `p[i]`) through a pointer whose block was released by an observed `free()`, or whose bytes carry glibc tcache metadata | Banner at the bottom of the editor (click to jump), rose gutter marker |
| **Out-of-bounds** (warning) | A subscript outside `[0, length)` when the length is *proven*: DWARF dimensions of a fixed array, or the exact byte size journaled when the heap block was allocated | Banner, amber gutter marker |
| **Memory leak** (orange) | The line just executed dropped the last reference to a *tracked* heap block (one your code allocated through a journaled call: the allocator family, `strdup`, `getline`, `asprintf`, `realpath`). `indirect` when the block is reachable only from another block lost on the same step | Banner, orange gutter marker, `[LEAKED]` card, timeline tick |
| `dangling` | A local that holds the address of a freed or purged block | Hazard tag on the local in *Locals* |
| `uaf_read` / `oob_read` | A local that received a value read from freed or out-of-bounds memory. The tag stays until the variable is assigned again or its frame returns | Hazard tag on the local in *Locals* |

Every warning names the access as written (`gone->id`, `scores[k]`), the pointer or
array, the read/write direction, and the released address or the index and length
involved. Inferred buffer lengths are good enough to draw a buffer but never produce an
out-of-bounds verdict, so the live warnings have no false positives from guessed
lengths. Valgrind still catches what the live analysis cannot follow (see
[Known limits](#known-limits)).

Leak verdicts are just as conservative. The heap readout says when a step gave none:

| Leak check | Meaning |
| --- | --- |
| `complete` | Every tracked block was judged; leaks on this step are reported |
| `truncated` | The pointer graph went past the node cap, so verdicts pause |
| `inconclusive` | Some references cannot be inspected: a word that could hide a pointer could not be read (an untracked container, a struct value in flight, a scan over budget), an allocator call is still in progress, or, from that line on, the program started a thread, declares thread-local variables, or ran user code out of sight that may hand memory to a library |
| `untracked` | The allocation journal is incomplete (it overflowed, a signal handler or a constructor allocated before it attached, the program defines its own `malloc` / `free`) or a backstop proved a free out of sight, so leak checks stop for the rest of the trace |

A block handed to a library call that may keep it (`putenv(s)`, `setvbuf(f, buf, …)`,
`tsearch(key, …)`) is *pinned*: it stays drawn and counted but is never reported as
leaked, since the library may still hold it.

## Keyboard shortcuts

| Shortcut | Action |
| --- | --- |
| `Ctrl+Enter` (`Cmd+Enter` on macOS) | Run, or re-run, the trace |
| `F10` | Step over (skip deeper call frames) |
| `F11` | Step into (next recorded stop) |
| `Shift+F11` | Step out (run until the current function returns) |
| `Shift+F10` | Step back |
| `F8` | Play / pause auto-play |
| `F5` | Continue to the next breakpoint (or the end of the recording) |
| `Shift+F5` | Reverse continue to the previous breakpoint (or the first step) |
| `Ctrl+F10` | Run to the cursor's line |
| `F9` | Toggle a breakpoint on the cursor's line (in the editor) |
| `Ctrl+Space` | Show suggestions (in the editor, while editing) |
| `Ctrl+Shift+Space` (`Cmd+Shift+Space` on macOS) | Show the signature of the call at the cursor (in the editor, while editing) |
| `Escape` | Close the suggestions, the signature or the hover (in the editor), or the open dialog, menu or popover |

The shortcuts work everywhere, including inside the editor and the stdin field, except
`F9`, `Ctrl+Space` and `Ctrl+Shift+Space`, which need the editor's cursor. `Ctrl+Space` and `Ctrl+Shift+Space` do
nothing while a trace is loaded, because the editor is read-only. None of them types text.

Every control is reachable with the keyboard. A group of choices (the visualizer tabs,
*Output* / *Input*, *Heat*, the graph view and the profile filters) is one Tab stop:
the arrow keys, `Home` and `End` move between its choices. The bar between the editor
and the visualizers takes focus too; `←` / `→` resize the panes and `Home` / `End`
jump to their limits. `Enter` in the *Window* popover applies the window.

## Security model

TraceLab compiles and executes whatever C code it receives. That is its purpose, so the
container is treated as a hostile-code sandbox:

- **Non-root, read-only container.** The service runs as uid 10001 with a read-only
  root filesystem, `cap_drop: ALL` and `no-new-privileges`. The only place an
  executable can be written is a `nosuid,nodev` tmpfs.
- **Custom seccomp profile.** It is Docker's default profile (pinned upstream
  `moby/profiles`) plus exactly one rule: `personality(ADDR_NO_RANDOMIZE)`, so GDB can
  disable ASLR and every run sees the same addresses.
- **`prlimit` on every process.** The compiler, GDB, the traced program and Valgrind
  (Memcheck and Callgrind)
  each get their own limits on address space, CPU time, file size and process count,
  with core dumps disabled. The traced program's limits are applied by GDB's
  `exec-wrapper`, so they are in place before its first instruction.
- **Deterministic cleanup.** Each child runs in its own process group, which is killed
  as a whole. `tini` reaps orphans as PID 1, and each session's workspace is removed
  however it ends; server shutdown also stops a running audit or profile instead of
  waiting for its time limit. The smoke test checks that no `gdb` or `valgrind` process
  survives a session.
- **Bounded session registry.** At most `TRACELAB_MAX_CONCURRENT_SESSIONS` (default 4)
  traces, audits and profiles run at once. Extra requests get `ServerBusy` (WebSocket close
  code 1013, HTTP 503).
- **Hardened API.** Same-origin WebSocket checks against cross-site WebSocket
  hijacking, a 256 KiB request body limit, source and stdin capped at 65,536
  characters each, and an XML parser that refuses DTDs.

There is **no authentication**, and submitted programs can open network sockets. Keep
the port on loopback (the default) or put an authenticating proxy and an egress
firewall in front of it. The threat model, the residual risks and the full list of
controls are in [docs/security.md](docs/security.md).

## Development

```bash
make help           # list every target
make setup          # install backend (uv, frozen lockfile) and frontend (npm ci) dependencies
make ci             # the backend, frontend and contract gates below, as CI runs them
```

| Target | What it runs |
| --- | --- |
| `make be-lint` / `be-format` | `ruff check` and `ruff format --check` (or apply fixes) |
| `make be-type` | `mypy --strict` |
| `make be-test` | `pytest` with coverage: unit tests plus integration tests against real gcc, gdb and valgrind |
| `make be-test-unit` / `be-test-int` | Only the unit tests (no toolchain needed), or only the integration tests |
| `make fe-type` / `fe-lint` / `fe-test` / `fe-build` | `tsc -b --noEmit`, `eslint --max-warnings=0`, Vitest, and the Vite production bundle |
| `make contracts` / `contracts-check` | Regenerate `frontend/src/api/contracts.gen.ts` from the Pydantic models, or fail on drift |
| `make docker-test` | Lint and unit tests inside the image build, then integration tests in the hardened sandbox |
| `make docker-smoke` | Build, boot the stack, and smoke-test the UI assets, a full AVL trace, deterministic addresses, an audit, the container hardening and process cleanup |
| `make demo-recordings` | Re-trace every preset with the real engine into `frontend/public/recordings/` (needs gcc and gdb); run it after editing a preset |
| `make fe-build-demo` / `fe-preview-demo` | Build the static demo into `frontend/dist-demo` (base path from `VITE_BASE_PATH`, default `/TraceLab/`), or serve that exact bundle on `:4173` |

The integration tests compile real C fixtures in
[backend/tests/fixtures/c/](backend/tests/fixtures/c/): the showcase (traced and audited
clean), AVL rotations, Dijkstra, DSU
forests (array and node table), DP matrices, `int **` matrices, circular and doubly
linked lists, quicksort, out-parameters, out-of-bounds accesses, Memcheck leak
categories, leaks with use-after-free, a segfault, an infinite loop and `scanf` input.
GitHub Actions ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs the backend
and frontend gates (including the static demo build), and in parallel `docker-test`,
`docker-smoke` and `docker-save` natively on amd64, plus an arm64 leg for public
repositories.

Every push to `main` that touches the frontend deploys the static demo with
[.github/workflows/pages.yml](.github/workflows/pages.yml), a pure Node build of the
committed recordings. A fork deploys its own copy under its own path once
*Settings → Pages → Source* is set to *GitHub Actions*. A Vitest test fails when a
preset changes without `make demo-recordings`, so a stale replay never ships. The
recordings reproduce byte for byte on the same machine; heap and stack addresses can
differ on another glibc or kernel.

### Repository layout

| Path | Contents |
| --- | --- |
| [backend/src/tracelab/](backend/src/tracelab/) | `sandbox/`, `gdb/`, `dwarf/`, `analysis/`, `heap/`, `inspect/`, `valgrind/`, `trace/`, `contracts/`, `api/` |
| [backend/tests/](backend/tests/) | `unit/`, `integration/` (real toolchain), `api/`, and the C fixtures |
| [backend/scripts/](backend/scripts/) | `dev.py` (the `make dev` supervisor), `export_schema.py`, `smoke.py`, `generate_demo_recordings.py` (`make demo-recordings`), `record_audit_fixtures.py` / `record_profile_fixtures.py` (`make audit-fixtures` / `profile-fixtures`), `bench_trace.py` (trace timing and MI command counts) |
| [frontend/src/](frontend/src/) | `api/` (wire client, generated contracts, recording format, demo recordings), `session/` (stores), `features/` (editor, controls, inspector, arrays, graph, visualizer, safety, audit, profile, report, recording, io, shell, demo), `presets/`, `lib/demoMode.ts` |
| [frontend/public/recordings/](frontend/public/recordings/) | One generated `<preset id>.tracelab.json` per preset, replayed by the static demo only |
| [docker/](docker/) | Multi-stage `Dockerfile`, `compose.yaml`, `entrypoint.sh`, `save-portable.sh`, `seccomp/` |
| [docs/](docs/) | Architecture, security and the milestone log |

## Configuration

The backend reads `TRACELAB_*` environment variables
([backend/src/tracelab/config.py](backend/src/tracelab/config.py)). The most useful ones:

| Variable | Default | Purpose |
| --- | --- | --- |
| `TRACELAB_WORKSPACE_ROOT` | `/sandbox/workspace` | Where per-session directories are created (`make dev` uses `/tmp/tracelab-workspace`) |
| `TRACELAB_MAX_CONCURRENT_SESSIONS` | `4` | Traces, audits and profiles running at once |
| `TRACELAB_SESSION_TASK_RESERVE` | `24` | Tasks added to each session's process limit per other session slot (the kernel counts them per UID); raise it if concurrent multi-threaded programs fail to start threads |
| `TRACELAB_MAX_STEPS` | `5000` | Recorded stops per trace |
| `TRACELAB_SESSION_TIMEOUT_SEC` | `60` | Wall-clock budget of one trace |
| `TRACELAB_STEP_INACTIVITY_TIMEOUT_SEC` | `3` | Longest a single step may run (catches infinite loops on one line) |
| `TRACELAB_VALGRIND_TIMEOUT_SEC` | `8` | Wall-clock budget of one audit |
| `TRACELAB_PROFILE_TIMEOUT_SEC` | `15` | Wall-clock budget of one Callgrind profile; a profile stopped by it keeps the costs counted so far |
| `TRACELAB_LEAK_SCAN_MAX_BYTES` | `262144` | Raw bytes one step may read to confirm a leak (globals plus blocks the crawl could not decode); over it the step is `inconclusive` |
| `TRACELAB_MAX_LEAKED_CARDS` | `8` | Newest leaked blocks drawn on the canvas |
| `TRACELAB_ALLOC_JOURNAL_CAPACITY` | `65536` | Allocator journal records per lap; each full lap is spilled into GDB, so a long run keeps an exact ledger |
| `TRACELAB_ALLOC_JOURNAL_SPILL_MAX_RECORDS` | `4194304` | Journal records GDB may hold unfetched (40 B each); past it leak checks turn off (`untracked`) |
| `TRACELAB_MAX_STACK_FRAMES` | `12000` | Frames one stop may read; a deeper stack ends the trace with an error |
| `TRACELAB_ALLOC_SHIM_OBJECT` | unset (image: `/usr/lib/tracelab/alloc_journal.o`) | Prebuilt journal shim; unset builds it once under `<workspace_root>/.alloc-shim/` |
| `TRACELAB_ALLOWED_ORIGINS` | `[]` | Extra browser origins as a JSON list (same-origin is always allowed) |
| `TRACELAB_STATIC_DIR` | unset | Serve the built frontend at `/` (set in the image) |

Docker and `make` variables: `TRACELAB_PORT` (host port, default `8080`),
`TRACELAB_IMAGE` (default `tracelab:latest`), `TRACELAB_CPUS` / `TRACELAB_MEMORY`
(container caps, default `2` / `2g`), `DOCKER_PLATFORM` (cross-build target),
`DEV_BACKEND_PORT`, and `TRACELAB_BACKEND_URL` (the Vite dev proxy target).

## Known limits

- Tracing needs a Linux kernel and a native CPU architecture. There is no `ptrace`
  under CPU emulation.
- Live memory-safety verdicts arrive with the next stop, so an access on the last line
  before exit, or one that crashes the program, is reported only by the Valgrind audit.
  `free(p); x = p->v;` written on a single line is missed, and pointer arithmetic
  (`*(p + i)`), interior pointers and casts of expressions are not followed.
- Inspection is capped to keep traces responsive: 256 array elements, 16×16 matrices,
  48 graph nodes, 5,000 steps.
- Live leak detection covers *tracked* blocks only. Ownership-transfer calls the journal
  does not wrap (`scandir`, `open_memstream`, `getcwd(NULL, 0)`, …) leave their blocks
  drawn but neither counted in bytes nor judged, and a block passed to
  `hsearch`-style APIs inside a struct value may be pinned only through its first word.
  A started thread makes leak checks `inconclusive` for the rest of the trace (other
  threads' stacks are not inspected), and encoded pointers (an XOR-linked list) are not
  followed. `exit()`, a crash or a timeout gives no exit heap report. The heap bytes
  count only tracked blocks; the readout's `untracked` blocks are not in them.
- Recording windows are conservative about what ran unseen: if any line before the
  window may have handed memory to a library (`putenv`, `setvbuf`, …) or started a
  thread, leak checks stay `inconclusive` for the whole window. The heap peak is measured
  at recorded stops only, so a peak reached before the window is not seen. A window
  bound counts breakpoint hits, so a `for` or `while` header counts once per loop, not
  once per iteration; in `over` mode a stop line hit only inside a stepped-over call
  ends the window at its next recorded stop.
- Callgrind counts from the start of `main` to its end (`--toggle-collect=main`), so
  constructors and `atexit` handlers are not in the profile. Inclusive costs are exact
  for functions, including mutual recursion; a line's inclusive cost in a mutually
  recursive function may count its deeper activations twice and is capped at its
  function's inclusive cost. A program that ignores `SIGTERM` and runs past the timeout
  is killed before Callgrind can write its profile, so it has no costs. Cache numbers
  describe the simulated cache, not your CPU.
- On arm64 (Apple silicon, Graviton), Valgrind mistakes plain branches for calls
  (upstream bug 529455), so the *CPU & cache* tab shows self instruction counts and
  totals only; call counts, *Ir / call* and inclusive costs are hidden. An endless `for (;;)` loop
  makes Callgrind run out of memory there instead of reaching the time limit, and the
  tab says so.
- C types are not part of the recording, so the bit inspector's width is your choice.
  It warns when the value does not fit that width or is an integer beyond 2^53 (already
  rounded on the wire). Values recorded as `∞` cannot be inspected.
- Dimmed blocks mean *no recorded stop*, not *unreachable*: calls made from library code
  (a `qsort` comparator) and every call in `over` mode leave no stops.
- Recordings open single-file programs only. Wire schema v6 recordings open as they are;
  v5 recordings are upgraded on import, and v4 ones also show "Heap not recorded".
- Editor IntelliSense is static analysis of the one buffer being edited. Macros are not
  expanded, so types or declarations produced by a macro are not followed. A cast in a
  member receiver (`((Node *)p)->`) does not resolve. The C library catalog has 447
  symbols across 16 headers: 15 ISO C99/C11 headers, POSIX `<strings.h>`, and the common
  POSIX string and I/O extensions. It leaves out the `float` / `long double` math
  variants, wide and multibyte characters, and process, signal and network calls the
  sandbox blocks. Its signatures omit `restrict`, and type-generic math macros are shown
  taking `double`. Suggestions and signatures are off while a trace is loaded.
- The report's PDF comes from the browser's print dialog, so page layout follows the
  browser's print engine. The LaTeX export targets pdflatex: characters outside ASCII
  in program text are written as `[U+XXXX]`. A trace's heap chart plots at most 600
  points (each keeps the highest stop of its run); `heap_series.csv` has every stop.
  A heap peak that no recorded stop held (before the recording window, or inside a
  stepped-over call) is drawn as a dashed level, not as a point on the curve.

## Further reading

- [docs/architecture.md](docs/architecture.md): the execution, inspection and Valgrind
  pipelines, the in-GDB extension, recording windows, the v6 wire contract, the
  memory-safety analyzer, live leak detection, the
  frontend stores, the
  array model, the graph layout engine, the editor overlays and the recording format.
- [docs/security.md](docs/security.md): the threat model, seccomp, `prlimit`, container
  hardening and the session registry.
- [docs/PROGRESS.md](docs/PROGRESS.md): the milestone log and the roadmap of planned
  milestones, with the engineering notes behind each decision.
- [CHANGELOG.md](CHANGELOG.md): the changes in each tagged release.
