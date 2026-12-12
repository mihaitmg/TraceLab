import type { ArraySnapshot, CompletedEvent, ExecutionSnapshot } from "../api/contracts";

export function snapshot(step: number, overrides: Partial<ExecutionSnapshot> = {}): ExecutionSnapshot {
  return {
    event: "snapshot",
    schema_version: 6,
    step,
    line: step + 1,
    source_file: "main.c",
    call_stack: ["main"],
    arrays: [],
    graph: { nodes: [], edges: [], logical_graph: null },
    logical_graph: null,
    stack_frames: { locals: {}, hazards: {}, callers: [] },
    value_origins: {},
    memory_warnings: [],
    stdout_delta: null,
    window: null,
    status: "running",
    heap: {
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
    },
    ...overrides,
  };
}

/**
 * A snapshot as a backend older than the caller-frame fields sends it (a server not yet
 * restarted, or an old recording): no `stack_frames.callers`, no `frame_depth` on arrays.
 */
export function withoutCallerFields(frame: ExecutionSnapshot): ExecutionSnapshot {
  const copy = structuredClone(frame) as unknown as { stack_frames: Record<string, unknown>; arrays: Record<string, unknown>[] };
  delete copy.stack_frames.callers;
  for (const array of copy.arrays) delete array.frame_depth;
  return copy as unknown as ExecutionSnapshot;
}

export function completed(totalSteps: number, overrides: Partial<CompletedEvent> = {}): CompletedEvent {
  return { event: "completed", total_steps: totalSteps, exit_code: 0, signal: null, stdout_delta: null, heap_exit: null, window: null, ...overrides };
}

/** Frames with the given call depths (`main` at depth 1). */
export function framesWithDepths(depths: number[]): ExecutionSnapshot[] {
  return depths.map((depth, i) => snapshot(i, { call_stack: ["main", ...Array.from({ length: depth - 1 }, (_, k) => `f${String(k + 1)}`)] }));
}

/**
 * Frames that walk the given `[call path, line]` stops; the path is `"main>f>g"`, leaf last.
 */
export function trail(stops: readonly (readonly [path: string, line: number])[], file = "main.c"): ExecutionSnapshot[] {
  return stops.map(([path, line], i) => snapshot(i, { call_stack: path.split(">"), line, source_file: file }));
}

/** A 1D array snapshot owned by the outermost frame; pass `overrides` for matrices. */
export function arraySnapshot(name: string, elements: (number | string)[], overrides: Partial<ArraySnapshot> = {}): ArraySnapshot {
  return {
    name,
    type: `int[${String(elements.length)}]`,
    kind: "array",
    element_type: "int",
    is_compound: false,
    capacity: null,
    elements,
    dimensions: null,
    rows: null,
    access: null,
    active_indices: {},
    frame_depth: 0,
    ...overrides,
  };
}
