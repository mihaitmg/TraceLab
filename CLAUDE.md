# TraceLab — Architectural & Engineering Specification

## 0. Language & Communication Policy
- **Strict English Only:** Conduct all conversations, architectural plans, code reviews, comments, documentation, and Git commit messages **exclusively in English**.
- **Strict No-Attribution Rule:** Never add `Co-Authored-By` trailers, AI attribution, "Generated with" lines, or Claude/AI watermarks anywhere — not in Git commit messages, PR descriptions, file headers, docstrings, comments, or documentation.

---

## 1. Project Mission
**TraceLab** is a deterministic, DWARF-driven C execution and memory visualization platform. It compiles user C source code with full debug symbols (`-g3 -O0`), traces execution step-by-step via GDB/MI, audits heap leaks and memory errors via Valgrind Memcheck, and renders live stack arrays, 2D matrices, heap structs, pointer meshes, and mathematical graph topologies in real time.

This repository is a **clean-slate, portfolio-grade rebuild** derived from the functional requirements and edge-case resolutions of the original prototype. The prototype's source exports were audited for zero feature loss and deleted at milestone M12; this specification and the code are now the only sources of truth.

---

## 2. Autonomous Engineering Mandate
Before writing production code, verify it against the invariants below and make deliberate architectural choices across:
1. **Tech Stack & Modularization:** Evaluate the legacy stack (Python/FastAPI + `pygdbmi` + GDB/Valgrind + React/TypeScript/Tailwind/Cytoscape.js). Keep what is optimal, modernize where justified, and **decompose monolithic files** (`gdb_engine.py`, `GraphVisualizer.tsx`) into clean, single-responsibility modules (e.g., MI transport, DWARF type resolver, lexical scope analyzer, heap lifecycle tracker, layout classifiers, SVG card builders, Cytoscape renderer).
2. **Containerization & Sandbox Security:** Design a reproducible, hardened Docker setup (multi-stage build, isolated `tmpfs` compilation workspace, GCC + GDB + Valgrind preinstalled, deterministic process cleanup with zero zombie GDB processes).
3. **CI/CD & Automated Testing:** Configure GitHub Actions workflows (`.github/workflows/ci.yml`) and a `Makefile` / task runner that automatically executes:
   - Backend unit & integration tests (`pytest` using real compiled C fixtures: AVL rotations, Dijkstra weighted graphs, DSU forests, 2D matrix DP, circular/doubly linked lists, intentional memory leaks & use-after-free).
   - Backend linting & static typechecking (`ruff`, `mypy` or `pyright`).
   - Frontend typechecking, linting, and production bundle build (`tsc --noEmit`, `eslint`, `vite build`).
4. **Incremental Git History:** Build the repository in logical, verified milestones and create clean **Conventional Commits** (`chore:`, `feat(backend):`, `feat(frontend):`, `test:`, `ci:`, `docs:`) after each passing stage.

---

## 3. Non-Negotiable Invariants & Edge-Case Resolutions (Must Preserve 100%)

### A. Zero Hardcoding Rule
- **NEVER** hardcode C struct names (`Node`, `AVLNode`, `Edge`, `UFNode`, `Graph`), struct member names (`next`, `prev`, `left`, `right`, `parent`, `weight`, `to`, `key`), or variable names (`i`, `j`, `left`, `right`, `pivot`, `dist`, `visited`, `T2`).
- All types, pointer relationships, array lengths, active subscript cursors, and graph projections must be inferred dynamically from DWARF metadata, lexical/syntactic analysis, and runtime pointer topology.

### B. Backend Debugger Engine (`GDB` + `DWARF` + `Valgrind`)
1. **High-Throughput Non-Blocking MI Pipe:**
   - Use tokenized GDB/MI commands (`<token>-data-evaluate-expression ...`, `<token>-exec-step`) with sub-millisecond polling (`~1.5ms`) and batched expression evaluation (`_eval_expr_batch`) so 2,000+ step recursive traces (e.g., 24-node AVL tree insertions/rotations) execute in a few seconds without `pygdbmi` 200ms sleep penalties.
   - Never mutate GDB's selected stack frame away from `frame 0` during variable inspection (avoid `--frame N` side-effects that corrupt subsequent `-exec-next`/`-exec-finish` calls).
2. **Configurable Step Granularity & Libc Blacklisting:**
   - Support `trace_mode: "into" | "over"` (default: `"into"`).
   - Configure `-gdb-set step-mode off`. When `-exec-step` enters external library/system frames (`malloc`, `free`, `printf`, `__libc_start_main`, `/usr/include/*`, `glibc`), automatically execute `-exec-finish` until control returns to the user's source file, and re-step if another user function call remains on that same line.
3. **Strict Scope-Aware Local Variable Filtering:**
   - GDB's `-stack-list-variables` exposes all stack frame variables from the function prologue.
   - Parse C declarations (including multi-declarator statements like `int left = 0, right = n - 1;` and `for (int i = 0; ...)` headers), `{ ... }` lexical block spans, and DWARF `symbol.line` / `symbol.is_argument`.
   - Omit any variable where `current_line < decl_line`, outside its `{ ... }` block, or on `current_line == decl_line` before its initializer has executed.
4. **Null-Pointer & Epilogue Persistence Guards:**
   - Check `is_null_or_invalid_address` (`0x0`, `NULL`, `(nil)`, `< 0x1000`) **before** constructing any dereference expression so `AVLNode *T2 = x->right;` (`0x0`) never triggers fatal memory read errors.
   - Catch any GDB `^error` locally inside `try...except` so a single expression failure never aborts the main stepping loop.
   - Retain active heap blocks across transient 1–2 step scope transitions (e.g., function epilogue closing braces `}`) unless explicitly `free()`d.
5. **3-State Heap Lifecycle & Valgrind Memcheck:**
   - Track heap blocks through `ALLOCATED` -> `FREED` (keep visible on the step `free()` executes so dangling pointers render with `[FREED]`) -> `PURGED`.
   - Provide an on-demand Valgrind Memcheck audit endpoint parsing XML/structured output into leak categories (`definitely lost`, `indirectly lost`, `possibly lost`, `still reachable`) and invalid read/write diagnostics.

### C. Frontend Visualization (`React` + `TypeScript` + `Cytoscape.js`)
1. **Dual-Mode Graph & Memory Mesh (`GraphVisualizer`):**
   - **Logical Graph (Topology):** Projects mathematical graphs $G = (V, E)$ from adjacency lists or pointer tables (`UFNode **nodes`), plus 1D self-indexed parent forests (`int parent[]`).
     - Suppress self-loops (`source === target`) in Logical mode.
     - Use the actual C struct pointer/attribute field name for edge labels—never fabricate `'w: 1'` on unweighted structs.
     - Stagger edge label offsets (`text-margin-x` / `text-margin-y`) so labels on crossing chords do not collide.
     - Render directional arrowheads proud of node boundaries (`target-distance-from-node: 3`, `target-arrow-shape: 'triangle'`).
- **Physical Memory (Pointers):** Renders SVG struct memory cards with discrete rows per field (using quote-aware balanced tokenization so char literals like `'{'` or `','` never split a field), explicit `⏚ NULL` ground symbols, floating pointer badges (`head ↓`, `curr ↓`), and `[FREED]`/`[FREED · DANGLING]` indicators.
2. **Topology-Adaptive Layout + Optional Preset Override:**
   - Default `layoutMode = "auto"`:
     - Layered longest-path / Sugiyama TB layout for trees, DSU forests, and directed graphs/DAGs (placing isolated 0-degree singleton nodes neatly in a right-hand grid so convergent edges like `2 -> 1` in Dijkstra never collapse nodes into a ball).
     - Ordered perimeter ring (`circle`) for circular linked lists.
     - Force-directed `cose` with radial anti-overlap guard (`minRadial = 155px`) for cyclic physical meshes.
   - Optional split-button dropdown on `Re-Layout / Center` allowing manual override to `Auto (Default)`, `Hierarchical (Tree)`, `Organic (Scattered)`, or `Circular (Ring)` across steps.
3. **Differential Cytoscape Reconciliation & Frame Smoothing:**
   - Update existing nodes/edges in-place via `cy.batch(...)` without wiping canvas coordinates between steps, with a 2-frame grace cache for transient epilogue drops.
4. **Array & 2D Matrix Visualizer (`ArrayVisualizer`):**
   - Renders 1D arrays, compound struct arrays, and 2D matrices (`int dp[R][C]`, `int **mat`) with syntactically verified active index pointers (`i`, `j`, `low`, `high`, `mid`, `pivot`) and matrix `[row][col]` coordinate highlights.

---

## 4. Workflow Rules
- **Plan First:** In Plan Mode, verify zero feature loss against this specification and `docs/`, and present the proposed stack, directory layout, Docker/CI setup, and milestone commit plan before creating files.
- **Verify Every Milestone:** Run tests/builds (`pytest`, `tsc`, `vite build`, Docker build) before committing each phase.
- **Cleanup:** Done at M12: the prototype's source exports were deleted once the rebuild passed every check. Do not reintroduce them.
