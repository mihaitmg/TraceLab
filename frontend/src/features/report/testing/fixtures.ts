/**
 * Builders of wire objects for the report tests. Not imported by application code, so the
 * bundler leaves it out of every chunk.
 */
import type {
  AuditResponse,
  CacheGeometry,
  ExecutionSnapshot,
  FunctionCost,
  HeapStats,
  LineCost,
  ProfileCosts,
  ProfileResponse,
  ValgrindDiagnostic,
  ValgrindFrame,
} from "../../../api/contracts";

export function heapStats(overrides: Partial<HeapStats> = {}): HeapStats {
  return {
    live_bytes: 0,
    live_blocks: 0,
    total_allocated_bytes: 0,
    total_allocs: 0,
    total_freed_bytes: 0,
    total_frees: 0,
    leaked_bytes: 0,
    leaked_blocks: 0,
    peak_bytes: 0,
    untracked_blocks: 0,
    leak_check: "complete",
    lost_before_window_bytes: 0,
    lost_before_window_blocks: 0,
    ...overrides,
  };
}

export function snapshot(step: number, line: number, overrides: Partial<ExecutionSnapshot> = {}): ExecutionSnapshot {
  return {
    event: "snapshot",
    schema_version: 6,
    step,
    line,
    source_file: "/sandbox/main.c",
    call_stack: ["main"],
    arrays: [],
    graph: { nodes: [], edges: [], logical_graph: null },
    logical_graph: null,
    stack_frames: { locals: {}, hazards: {}, callers: [] },
    value_origins: {},
    memory_warnings: [],
    heap: null,
    stdout_delta: null,
    window: null,
    status: "running",
    ...overrides,
  };
}

export function costs(overrides: Partial<ProfileCosts> = {}): ProfileCosts {
  return { ir: 0, dr: 0, dw: 0, i1mr: 0, d1mr: 0, d1mw: 0, ilmr: 0, dlmr: 0, dlmw: 0, ...overrides };
}

export function frameOf(fn: string, line: number, user = true): ValgrindFrame {
  return { ip: "0x1", fn, file: user ? "main.c" : "", line: user ? line : 0, is_user_code: user };
}

export function diagnostic(overrides: Partial<ValgrindDiagnostic> = {}): ValgrindDiagnostic {
  return {
    id: "0x1",
    kind: "InvalidRead",
    what: "Invalid read of size 4",
    aux: [],
    bytes_leaked: 0,
    blocks_leaked: 0,
    file: "main.c",
    line: 7,
    function: "main",
    occurrences: 1,
    stack: [frameOf("main", 7)],
    ...overrides,
  };
}

export function auditResult(overrides: Partial<AuditResponse> = {}): AuditResponse {
  return {
    status: "completed",
    is_clean: false,
    compile_error: null,
    detail: null,
    exit_code: 0,
    signal: null,
    stdout: "",
    stderr: "",
    log: "",
    heap_summary: { in_use_at_exit_bytes: 40, in_use_at_exit_blocks: 1, total_allocs: 2, total_frees: 1, total_bytes_allocated: 80 },
    leak_summary: {
      definitely_lost_bytes: 40,
      definitely_lost_blocks: 1,
      indirectly_lost_bytes: 0,
      indirectly_lost_blocks: 0,
      possibly_lost_bytes: 0,
      possibly_lost_blocks: 0,
      still_reachable_bytes: 0,
      still_reachable_blocks: 0,
      suppressed_bytes: 0,
      suppressed_blocks: 0,
    },
    errors: [
      diagnostic({ occurrences: 3 }),
      diagnostic({ id: "0x2", kind: "Leak_DefinitelyLost", what: "40 bytes in 1 blocks are definitely lost", bytes_leaked: 40, blocks_leaked: 1, line: 4, stack: [frameOf("malloc", 0, false), frameOf("main", 4)] }),
    ],
    heap_sites: [
      { file: "main.c", line: 4, function: "main", callees: ["malloc"], cur_bytes: 40, cur_blocks: 1, total_bytes: 80, total_blocks: 2, freed_bytes: 40, freed_blocks: 1 },
    ],
    ...overrides,
  };
}

/** A geometry whose sizes no real default uses, so a hardcoded size cannot pass a test. */
export const TEST_CACHE: CacheGeometry = {
  simulated: true,
  levels: [
    { name: "I1", size_bytes: 32768, line_bytes: 64, associativity: 8 },
    { name: "D1", size_bytes: 49152, line_bytes: 64, associativity: 12 },
    { name: "LL", size_bytes: 3145728, line_bytes: 64, associativity: 12 },
  ],
};

export function fnCost(name: string, selfIr: number, overrides: Partial<FunctionCost> = {}): FunctionCost {
  return { name, file: "main.c", is_user: true, calls: 1, self_cost: costs({ ir: selfIr }), inclusive_cost: costs({ ir: selfIr }), ...overrides };
}

export function lineCost(line: number, fn: string, selfIr: number): LineCost {
  return { file: "main.c", line, function: fn, calls: 0, self_cost: costs({ ir: selfIr }), inclusive_cost: costs({ ir: selfIr }) };
}

export function profileResult(overrides: Partial<ProfileResponse> = {}): ProfileResponse {
  const totals = costs({ ir: 1000, dr: 300, dw: 100, i1mr: 10, d1mr: 20, d1mw: 5, ilmr: 2, dlmr: 4, dlmw: 1 });
  return {
    status: "completed",
    compile_error: null,
    detail: null,
    exit_code: 0,
    signal: null,
    stdout: "",
    stderr: "",
    log: "",
    complete: true,
    call_graph_reliable: true,
    bind_now: true,
    cache: TEST_CACHE,
    totals,
    user_self: costs({ ir: 600 }),
    functions: [
      fnCost("main", 400, { calls: 1, inclusive_cost: costs({ ir: 600 }) }),
      fnCost("work", 200, { calls: 4 }),
      fnCost("printf", 400, { is_user: false, file: "", calls: 2 }),
    ],
    functions_dropped: 0,
    lines: [lineCost(3, "work", 200), lineCost(6, "main", 400)],
    ...overrides,
  };
}
