import { describe, expect, it } from "vitest";
import type { ExecutionSnapshot } from "./contracts";
import { completed } from "../test/builders";
import { safetyFrame } from "../test/safetyFixtures";
import { buildRecording, MAX_RECORDING_BYTES, parseRecording, RecordingError, recordingFileName, serializeRecording } from "./recording";

// Real recorded wire-v4 snapshots, verbatim as the backend sent them.
const first = safetyFrame("uaf_before_free");
const second = safetyFrame("uaf_after_free");
const frames: ExecutionSnapshot[] = [first, second, safetyFrame("uaf_read")];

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
      schema_version: 4,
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
    [JSON.stringify({ ...rec, schema_version: 3 }), "This recording was made with wire schema v3; this TraceLab reads v4. Re-record it from its source."],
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

  it("refuses oversized text before parsing", () => {
    expect(() => parseRecording(" ".repeat(MAX_RECORDING_BYTES + 1))).toThrow("This recording is larger than 64 MiB.");
  });

  it("names files after the preset and the UTC time", () => {
    expect(recordingFileName(rec)).toBe("tracelab-quicksort-20261206-090503.tracelab.json");
    expect(recordingFileName({ ...rec, preset_id: null })).toBe("tracelab-program-20261206-090503.tracelab.json");
  });
});
