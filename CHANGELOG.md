# Changelog

All notable changes to TraceLab are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this
project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html). The wire
contract between backend and frontend has its own `SCHEMA_VERSION`, independent of the
release version.

## [1.0.0] - 2026-12-26

The first tagged release. It covers the full rebuild (milestones M0–M17 in
[docs/PROGRESS.md](docs/PROGRESS.md)) and the hardening waves that followed it.
Wire schema: **v6**. Recordings from schema v4 and v5 are upgraded on import.

### Added

- **Step-by-step C tracing.** Programs compile with `-g3 -O0` and run under GDB/MI over a
  non-blocking, tokenized transport. A stdlib-only Python extension inside GDB reads
  every frame's variables and the pointer graph in one MI command each. Granularity is
  *into* or *over*. Recording windows run natively to a start `{line, hit}` and stop
  after a stop bound.
- **Visualizers.** Arrays and 2D matrices with proven index cursors, value origins and
  step diffs (`int **` and struct-owned buffers included). A Cytoscape pointer graph with
  physical memory cards and a logical view (trees, union-find forests, adjacency lists),
  topology-adaptive layouts with overrides. Struct, field and variable names are never
  hardcoded: shapes come from DWARF, C syntax and the runtime pointer topology.
- **Live memory safety.** Use-after-free and out-of-bounds warnings on the line that
  commits them, with `dangling`, `uaf_read` and `oob_read` hazard tags on locals.
  Out-of-bounds verdicts use proven lengths only.
- **Exact heap accounting.** A link-time allocator journal shim records every
  allocation, reallocation and free the user's code makes, including those of `strdup`,
  `getline`, `asprintf` and `realpath`, with its exact size and site line. It
  drives live leak detection on the line that drops the last reference, per-step heap
  statistics, a timeline heap strip and a Memcheck-style exit report.
- **Valgrind Memcheck audit.** Leak categories, invalid reads and writes with their
  *alloc'd at* / *free'd at* stacks, editor markers, click-to-jump frames and an
  *Allocation sites* table.
- **Callgrind CPU profile.** Exact self and inclusive `Ir` per function and per line
  (exact under mutual recursion), an optional simulated cache of fixed geometry that is
  always labelled *simulated*, and a CPU heat mode in the editor.
- **Debugger-grade editor.** A complete Monaco C theme, gutter breakpoints with
  *Continue*, *Reverse continue* and *Run to cursor* over the recording, a scrub-synced
  heatmap, dimmed blocks with no recorded stop, inline and hover values, and a bitwise /
  IEEE 754 inspector.
- **C IntelliSense.** Offline, scope-aware completions for members, locals, user symbols,
  a 447-symbol libc catalog over 16 headers, keywords, snippets, directives and headers,
  plus signature help and static declaration hovers.
- **Recordings and reports.** Versioned `.tracelab.json` export and import. *Export
  report* runs any missing trace, audit or profile in sequence, then writes PDF (print),
  HTML, LaTeX, Markdown, CSV, JSON or SARIF 2.1.0.
- **Static demo.** A `VITE_DEMO_MODE` build for GitHub Pages that replays engine-generated
  recordings of every preset, including a multi-structure showcase.
- **Deployment.** A hardened Docker image for `linux/amd64` and `linux/arm64`,
  `make docker-run`, and a portable offline archive (`make docker-save`). `make dev` runs
  the backend and Vite together after a toolchain check.

### Changed

- **Performance.** The heap ledger indexes blocks by lifecycle state, so a step costs
  O(active blocks): a trace that frees 10,000 blocks in one step went from 13.85 s to
  5.83 s. The graph canvas writes only changed Cytoscape data: 74,775 writes fell to
  1,091 over a 2,624-step AVL recording. Streaming frame updates no longer re-render the
  app shell.
- **Accessibility.** Radio groups and tab lists are one Tab stop with arrow, `Home` and
  `End` navigation. The pane splitter is a keyboard-operable separator. The export dialog
  keeps focus inside and returns it on close, and `Escape` closes only the most
  recently opened layer. The auto-play
  interval is announced, and disabled controls explain why.
- **Narrow windows.** The frame inspector opens below the `lg` breakpoint, and the
  execution bar stays within narrow windows.
- **Module decomposition.** Large modules were split along cohesive boundaries
  (`features/graph/layouts.ts`, `inspect/arrays.py`), with no behaviour change.

### Fixed

- **Analysis.** No false use-after-free or out-of-bounds warning when a line rebinds a
  pointer before using it. Comma operands, ternaries and chained stores are read in C
  evaluation order. GDB runs with `may-call-functions off`, and expressions with side
  effects are never evaluated.
- **Heap and crawl.** glibc's tcache key is learned per process, so a live struct that
  looks like a tcache entry is no longer marked freed. Heap 1D buffers are sized from the
  ledger (`malloc`, `calloc`, `realloc`), jagged rows are sized one by one, and empty GNU
  structs no longer end a trace.
- **Trace lifecycle.** Every trace failure maps to a structured error event that names
  no sandbox path. A cancelled compile stops and reaps `gcc` at once, and late teardown
  failures are logged, never swallowed.
- **Frontend.** Stale run events and imports are ignored, sibling subtrees no longer
  overlap in tree layouts, and report status is accurate after a cancel or a cut-off
  Memcheck report.
- **Editor grammar.** CRLF-continued literals, directive comments, typedef declarator
  groups, nested `for` scopes and file-scope compound literals are handled correctly.

### Security

- Programs run as uid 10001 in a read-only container with no capabilities,
  `no-new-privileges`, and a seccomp profile: Docker's default (pinned upstream
  `moby/profiles`) plus one `personality(ADDR_NO_RANDOMIZE)` rule.
- Every child process gets its own `prlimit` caps, set before the traced program's first
  instruction. `tini` reaps orphans, and the smoke test asserts that no `gdb` or
  `valgrind` process outlives a session.
- The API checks the WebSocket origin, limits the request body to 256 KiB, caps source
  and stdin, answers a non-numeric `Content-Length` with 400, and parses XML without DTDs.
- The smoke test reads the root filesystem's `ST_RDONLY` mount flag, so the read-only
  check can fail.

[1.0.0]: https://github.com/mihaitmg/TraceLab/releases/tag/v1.0.0
