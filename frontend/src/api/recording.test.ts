import { describe, expect, it } from "vitest";
import type { ExecutionSnapshot } from "./contracts";
import { completed } from "../test/builders";
import { safetyFrame } from "../test/safetyFixtures";
import { buildRecording, LEGACY_SCHEMA_VERSIONS, MAX_RECORDING_BYTES, parseRecording, RecordingError, recordingFileName, serializeRecording, upgradeFrame } from "./recording";

// Real recorded wire-v5 snapshots, upgraded to the current schema the way an import does.
const v5Frame = (name: Parameters<typeof safetyFrame>[0]) => upgradeFrame(structuredClone(safetyFrame(name)) as unknown as Record<string, unknown>);
const first = v5Frame("uaf_before_free");
const second = v5Frame("uaf_after_free");
const frames: ExecutionSnapshot[] = [first, second, v5Frame("uaf_read")];

const rec = buildRecording({
  sources: [{ name: "main.c", code: "int main(){}" }],
  stdin: null,
  presetId: "quicksort",
  traceMode: "into",
  window: null,
  status: "completed",
  frames,
  terminal: completed(3),
  now: new Date("2026-12-06T09:05:03Z"),
});

function withFirstStack(stackFrames: unknown): string {
  return JSON.stringify({ ...rec, frames: [{ ...first, stack_frames: stackFrames }] });
}

describe("recording format v1", () => {
  it("builds the v1 envelope", () => {
    expect(rec).toMatchObject({
      format: "tracelab.recording",
      version: 1,
      schema_version: 6,
      created_at: "2026-12-06T09:05:03.000Z",
      preset_id: "quicksort",
      trace_mode: "into",
      status: "completed",
    });
    expect(rec.frames).toHaveLength(3);
  });

  it("keeps the envelope fields in the documented order", () => {
    expect(Object.keys(rec)).toEqual(["format", "version", "schema_version", "created_at", "sources", "stdin", "preset_id", "trace_mode", "window", "status", "frames", "terminal"]);
  });

  it("round-trips through JSON", () => {
    expect(parseRecording(serializeRecording(rec))).toEqual(rec);
  });

  it("drops unknown envelope keys", () => {
    expect(parseRecording(JSON.stringify({ ...rec, extra: 1 }))).not.toHaveProperty("extra");
  });

  it("accepts a recording without a terminal event", () => {
    expect(parseRecording(JSON.stringify({ ...rec, status: "cancelled", terminal: null })).terminal).toBeNull();
  });

  it.each([
    ["nope", "This file is not valid JSON."],
    [serializeRecording(rec).slice(0, 200), "This file is not valid JSON."],
    ["[1, 2]", "This file is not a TraceLab recording."],
    [JSON.stringify({ format: "other" }), "This file is not a TraceLab recording."],
    [JSON.stringify({ ...rec, version: 2 }), "This recording uses format version 2; this TraceLab reads version 1. Update TraceLab to open it."],
    [JSON.stringify({ ...rec, version: 0 }), "This file is not a TraceLab recording."],
    [JSON.stringify({ ...rec, version: "1" }), "This file is not a TraceLab recording."],
    [JSON.stringify({ ...rec, schema_version: 3 }), "This recording was made with wire schema v3; this TraceLab reads v6. Re-record it from its source."],
    [JSON.stringify({ ...rec, frames: [] }), "This recording has no steps."],
    [JSON.stringify({ ...rec, frames: {} }), "This recording is malformed (frames)."],
    [JSON.stringify({ ...rec, frames: [first, null] }), "Step 2 of this recording is malformed (frame)."],
    [JSON.stringify({ ...rec, frames: [first, { ...second, call_stack: "main" }] }), "Step 2 of this recording is malformed (call_stack)."],
    [JSON.stringify({ ...rec, frames: [{ ...first, schema_version: 3 }] }), "Step 1 of this recording is malformed (schema_version)."],
    [JSON.stringify({ ...rec, frames: [{ ...first, line: -1 }] }), "Step 1 of this recording is malformed (line)."],
    [JSON.stringify({ ...rec, frames: [{ ...first, graph: { nodes: [] } }] }), "Step 1 of this recording is malformed (graph.edges)."],
    [withFirstStack(null), "Step 1 of this recording is malformed (stack_frames)."],
    [withFirstStack({ ...first.stack_frames, hazards: [] }), "Step 1 of this recording is malformed (stack_frames.hazards)."],
    [withFirstStack({ ...first.stack_frames, callers: {} }), "Step 1 of this recording is malformed (stack_frames.callers)."],
    [withFirstStack({ ...first.stack_frames, callers: [{ depth: 0, function: "main", line: 3, locals: {} }] }), "Step 1 of this recording is malformed (stack_frames.callers[0].hazards)."],
    [withFirstStack({ ...first.stack_frames, callers: [{ depth: 0, function: "main", line: 3, locals: null, hazards: {} }] }), "Step 1 of this recording is malformed (stack_frames.callers[0].locals)."],
    [withFirstStack({ ...first.stack_frames, callers: [{ depth: 0, function: "main", line: null, locals: {}, hazards: {} }, { depth: 1.5, function: "f", line: 2, locals: {}, hazards: {} }] }), "Step 1 of this recording is malformed (stack_frames.callers[1].depth)."],
    [JSON.stringify({ ...rec, sources: [] }), "This recording is malformed (sources)."],
    [JSON.stringify({ ...rec, sources: [{ name: "", code: "" }] }), "This recording is malformed (sources)."],
    [JSON.stringify({ ...rec, trace_mode: "sideways" }), "This recording is malformed (trace_mode)."],
    [JSON.stringify({ ...rec, status: "running" }), "This recording is malformed (status)."],
    [JSON.stringify({ ...rec, stdin: 5 }), "This recording is malformed (stdin)."],
    [JSON.stringify({ ...rec, terminal: { event: "snapshot" } }), "This recording is malformed (terminal)."],
    [JSON.stringify({ ...rec, frames: [{ ...first, logical_graph: {} }] }), "Step 1 of this recording is malformed (logical_graph.nodes)."],
    [JSON.stringify({ ...rec, frames: [{ ...first, logical_graph: [] }] }), "Step 1 of this recording is malformed (logical_graph)."],
    [JSON.stringify({ ...rec, frames: [{ ...first, logical_graph: { nodes: [], edges: {}, is_forest: false } }] }), "Step 1 of this recording is malformed (logical_graph.edges)."],
    [JSON.stringify({ ...rec, frames: [{ ...first, logical_graph: { nodes: [], edges: [] } }] }), "Step 1 of this recording is malformed (logical_graph.is_forest)."],
    [JSON.stringify({ ...rec, frames: [{ ...first, graph: { ...first.graph, logical_graph: { edges: [] } } }] }), "Step 1 of this recording is malformed (graph.logical_graph.nodes)."],
    [JSON.stringify({ ...rec, terminal: { event: "completed" } }), "This recording is malformed (terminal.total_steps)."],
    [JSON.stringify({ ...rec, terminal: { ...completed(3), exit_code: "0" } }), "This recording is malformed (terminal.exit_code)."],
    [JSON.stringify({ ...rec, terminal: { ...completed(3), signal: 9 } }), "This recording is malformed (terminal.signal)."],
    [JSON.stringify({ ...rec, terminal: { ...completed(3), stdout_delta: [] } }), "This recording is malformed (terminal.stdout_delta)."],
    [JSON.stringify({ ...rec, terminal: { ...completed(3), heap_exit: 1 } }), "This recording is malformed (terminal.heap_exit)."],
    [JSON.stringify({ ...rec, terminal: { ...completed(3), window: "all" } }), "This recording is malformed (terminal.window)."],
    [JSON.stringify({ ...rec, terminal: { event: "error", detail: "boom" } }), "This recording is malformed (terminal.error_type)."],
    [JSON.stringify({ ...rec, terminal: { event: "error", error_type: "Crash" } }), "This recording is malformed (terminal.detail)."],
    [JSON.stringify({ ...rec, terminal: { event: "compile_error" } }), "This recording is malformed (terminal.stderr)."],
  ])("refuses %#", (text, message) => {
    expect(() => parseRecording(text)).toThrow(new RecordingError(message));
  });

  it("accepts frames without a logical graph, or with a null or well-formed one", () => {
    const missing = structuredClone(first) as unknown as Record<string, unknown>;
    delete missing.logical_graph;
    const logical = { nodes: [], edges: [], is_forest: true };
    const parsed = parseRecording(JSON.stringify({ ...rec, frames: [missing, { ...second, logical_graph: null }, { ...second, logical_graph: logical, graph: { ...second.graph, logical_graph: logical } }] }));
    expect(parsed.frames.map((f) => f.logical_graph ?? null)).toEqual([null, null, logical]);
  });

  it("accepts every well-formed terminal event", () => {
    for (const terminal of [
      completed(3),
      { ...completed(3), exit_code: null, signal: "SIGSEGV", stdout_delta: "out", window: { start_reached: true, stop_reached: false, stop_line: null, tail_fast_forwarded: false } },
      { event: "error", error_type: "Timeout", detail: "too slow" },
      { event: "compile_error", stderr: "main.c:1: error" },
    ]) {
      expect(parseRecording(JSON.stringify({ ...rec, status: "failed", terminal })).terminal).toEqual(terminal);
    }
  });

  it("rejects schema 3 and 7 with the existing messages", () => {
    expect(() => parseRecording(JSON.stringify({ ...rec, schema_version: 3 }))).toThrow("This recording was made with wire schema v3; this TraceLab reads v6. Re-record it from its source.");
    expect(() => parseRecording(JSON.stringify({ ...rec, schema_version: 7 }))).toThrow("This recording was made with wire schema v7; this TraceLab reads v6. Re-record it from its source.");
  });

  it("round-trips a v6 recording unchanged", () => {
    const parsed = parseRecording(serializeRecording(rec));
    expect(parsed).toEqual(rec);
    expect(parsed.frames[0]?.heap).toMatchObject({ lost_before_window_bytes: 0, lost_before_window_blocks: 0 });
  });

  it("names the faulty field when heap is not an object or null", () => {
    for (const heap of [5, "x", [], undefined]) {
      expect(() => parseRecording(JSON.stringify({ ...rec, frames: [{ ...first, heap }] }))).toThrow("Step 1 of this recording is malformed (heap).");
    }
  });

  it("upgrades a v4 recording", () => {
    expect(LEGACY_SCHEMA_VERSIONS).toEqual([4, 5]);
    const v4 = (frame: ExecutionSnapshot) => {
      const copy = structuredClone(frame) as unknown as Record<string, unknown>;
      delete copy.heap;
      copy.schema_version = 4;
      return copy;
    };
    const frame = v4(first);
    frame.graph = {
      nodes: [{ id: "0x1", type: "node", c_type: "struct node", label: "n", status: "active", fields: {}, is_active: true, is_freed: false, is_dangling: false, pointers: [], self_ref_order: [], freed_via: null, freed_by: null }],
      edges: [],
      logical_graph: null,
    };
    frame.memory_warnings = [{ kind: "out_of_bounds", access: "write", line: 4, function: "main", expression: "a[9]", pointer: "a", address: null, freed_via: null, index: 9, length: 4, target: null }];
    const terminal = { event: "completed", total_steps: 1, exit_code: 0, signal: null, stdout_delta: null };
    const parsed = parseRecording(JSON.stringify({ ...rec, schema_version: 4, frames: [frame], terminal }));
    expect(parsed.schema_version).toBe(6);
    const out = parsed.frames[0];
    expect(out?.schema_version).toBe(6);
    expect(out?.heap).toBeNull();
    expect(out?.window).toBeNull();
    expect(out?.graph.nodes[0]).toMatchObject({ allocation: null, leak: null });
    expect(out?.memory_warnings[0]).toMatchObject({ allocation: null, leak_kind: null, last_reachable_step: null, kind: "out_of_bounds" });
    expect(parsed.terminal).toMatchObject({ event: "completed", heap_exit: null, window: null });
  });

  it("upgrades a v5 recording", () => {
    const v5 = (frame: ExecutionSnapshot) => {
      const copy = structuredClone(frame) as unknown as Record<string, unknown>;
      delete copy.window;
      copy.schema_version = 5;
      copy.heap = { live_bytes: 8, live_blocks: 1, total_allocated_bytes: 8, total_allocs: 1, total_freed_bytes: 0, total_frees: 0, leaked_bytes: 0, leaked_blocks: 0, peak_bytes: 8, untracked_blocks: 0, leak_check: "complete" };
      return copy;
    };
    const terminal = { event: "completed", total_steps: 1, exit_code: 0, signal: null, stdout_delta: null, heap_exit: null };
    const envelope: Record<string, unknown> = { ...rec, schema_version: 5, frames: [v5(first), { ...v5(second), heap: null }], terminal };
    delete envelope.window;
    const parsed = parseRecording(JSON.stringify(envelope));
    expect(parsed.schema_version).toBe(6);
    expect(parsed.window).toBeNull();
    expect(parsed.frames.map((f) => f.window)).toEqual([null, null]);
    expect(parsed.frames.map((f) => f.schema_version)).toEqual([6, 6]);
    expect(parsed.frames[0]?.heap).toMatchObject({ live_bytes: 8, lost_before_window_bytes: 0, lost_before_window_blocks: 0 });
    expect(parsed.frames[1]?.heap).toBeNull();
    expect(parsed.terminal).toMatchObject({ event: "completed", window: null });
  });

  it("round-trips the recording window of a v6 recording", () => {
    const window = { start: { line: 42, hit: 3 }, stop: { line: 80, hit: 1 } };
    const withWindow = { ...rec, window };
    expect(parseRecording(serializeRecording(withWindow)).window).toEqual(window);
    const missing: Record<string, unknown> = { ...rec };
    delete missing.window;
    expect(parseRecording(JSON.stringify(missing)).window).toBeNull();
  });

  it.each([{}, { start: { line: 0 } }, { stop: { line: 3, hit: 0 } }, { start: { line: 3, hit: 1_000_001 } }, "L42", { start: null, stop: null }])("refuses a malformed recording window %#", (window) => {
    expect(() => parseRecording(JSON.stringify({ ...rec, window }))).toThrow("This recording is malformed (window).");
  });

  it("refuses oversized text before parsing", () => {
    expect(() => parseRecording(" ".repeat(MAX_RECORDING_BYTES + 1))).toThrow("This recording is larger than 64 MiB.");
  });

  it("names files after the preset and the UTC time", () => {
    expect(recordingFileName(rec)).toBe("tracelab-quicksort-20261206-090503.tracelab.json");
    expect(recordingFileName({ ...rec, preset_id: null })).toBe("tracelab-program-20261206-090503.tracelab.json");
  });
});
