import type { CompletedEvent, ExecutionSnapshot } from "../api/contracts";

export function snapshot(step: number, overrides: Partial<ExecutionSnapshot> = {}): ExecutionSnapshot {
  return {
    event: "snapshot",
    schema_version: 2,
    step,
    line: step + 1,
    source_file: "main.c",
    call_stack: ["main"],
    arrays: [],
    graph: { nodes: [], edges: [], logical_graph: null },
    logical_graph: null,
    stack_frames: { locals: {}, callers: [] },
    value_origins: {},
    stdout_delta: null,
    status: "running",
    ...overrides,
  };
}

export function completed(totalSteps: number, overrides: Partial<CompletedEvent> = {}): CompletedEvent {
  return { event: "completed", total_steps: totalSteps, exit_code: 0, signal: null, stdout_delta: null, ...overrides };
}

/** Frames with the given call depths (`main` at depth 1). */
export function framesWithDepths(depths: number[]): ExecutionSnapshot[] {
  return depths.map((depth, i) => snapshot(i, { call_stack: ["main", ...Array.from({ length: depth - 1 }, (_, k) => `f${String(k + 1)}`)] }));
}
