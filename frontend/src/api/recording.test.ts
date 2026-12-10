import { describe, expect, it } from "vitest";
import type { ExecutionSnapshot } from "./contracts";
import { completed } from "../test/builders";
import { safetyFrame } from "../test/safetyFixtures";
import { buildRecording, LEGACY_SCHEMA_VERSIONS, MAX_RECORDING_BYTES, parseRecording, RecordingError, recordingFileName, serializeRecording, upgradeFrame } from "./recording";

// Real recorded wire-v4 snapshots, upgraded to the current schema the way an import does.
const v4Frame = (name: Parameters<typeof safetyFrame>[0]) => upgradeFrame(structuredClone(safetyFrame(name)) as unknown as Record<string, unknown>);
const first = v4Frame("uaf_before_free");
const second = v4Frame("uaf_after_free");
const frames: ExecutionSnapshot[] = [first, second, v4Frame("uaf_read")];

const rec = buildRecording({
  sources: [{ name: "main.c", code: "int main(){}" }],
  stdin: null,
  presetId: "quicksort",
  traceMode: "into",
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
      schema_version: 5,
      created_at: "2026-12-06T09:05:03.000Z",
      preset_id: "quicksort",
      trace_mode: "into",
      status: "completed",
    });
    expect(rec.frames).toHaveLength(3);
  });

  it("keeps the envelope fields in the documented order", () => {
    expect(Object.keys(rec)).toEqual(["format", "version", "schema_version", "created_at", "sources", "stdin", "preset_id", "trace_mode", "status", "frames", "terminal"]);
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
    [JSON.stringify({ ...rec, schema_version: 3 }), "This recording was made with wire schema v3; this TraceLab reads v5. Re-record it from its source."],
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
  ])("refuses %#", (text, message) => {
    expect(() => parseRecording(text)).toThrow(new RecordingError(message));
  });

  it("rejects schema 3 and 6 with the existing messages", () => {
    expect(() => parseRecording(JSON.stringify({ ...rec, schema_version: 3 }))).toThrow("This recording was made with wire schema v3; this TraceLab reads v5. Re-record it from its source.");
    expect(() => parseRecording(JSON.stringify({ ...rec, schema_version: 6 }))).toThrow("This recording was made with wire schema v6; this TraceLab reads v5. Re-record it from its source.");
  });

  it("round-trips a v5 recording unchanged", () => {
    const parsed = parseRecording(serializeRecording(rec));
    expect(parsed).toEqual(rec);
    expect(parsed.frames[0]?.heap).toBeNull();
  });

  it("names the faulty field when heap is not an object or null", () => {
    for (const heap of [5, "x", [], undefined]) {
      expect(() => parseRecording(JSON.stringify({ ...rec, frames: [{ ...first, heap }] }))).toThrow("Step 1 of this recording is malformed (heap).");
    }
  });

  it("upgrades a v4 recording", () => {
    expect(LEGACY_SCHEMA_VERSIONS).toEqual([4]);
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
    expect(parsed.schema_version).toBe(5);
    const out = parsed.frames[0];
    expect(out?.schema_version).toBe(5);
    expect(out?.heap).toBeNull();
    expect(out?.graph.nodes[0]).toMatchObject({ allocation: null, leak: null });
    expect(out?.memory_warnings[0]).toMatchObject({ allocation: null, leak_kind: null, last_reachable_step: null, kind: "out_of_bounds" });
    expect(parsed.terminal).toMatchObject({ event: "completed", heap_exit: null });
  });

  it("refuses oversized text before parsing", () => {
    expect(() => parseRecording(" ".repeat(MAX_RECORDING_BYTES + 1))).toThrow("This recording is larger than 64 MiB.");
  });

  it("names files after the preset and the UTC time", () => {
    expect(recordingFileName(rec)).toBe("tracelab-quicksort-20261206-090503.tracelab.json");
    expect(recordingFileName({ ...rec, preset_id: null })).toBe("tracelab-program-20261206-090503.tracelab.json");
  });
});
