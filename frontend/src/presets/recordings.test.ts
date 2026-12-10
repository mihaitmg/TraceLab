// @vitest-environment node
/// <reference types="node" />
/**
 * The static demo's committed recordings (`make demo-recordings`): one per preset, each
 * accepted by the strict import parser and traced from the preset's current source, so a
 * preset edited without re-recording fails here instead of shipping a stale replay.
 */
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { gzipSync } from "node:zlib";
import { describe, expect, it } from "vitest";
import { SCHEMA_VERSION } from "../api/contracts";
import { parseRecording, type TraceRecording } from "../api/recording";
import { DEFAULT_SOURCE_NAME } from "../session/sourceFiles";
import { PRESETS } from ".";

const RECORDINGS_DIR = new URL("../../public/recordings/", import.meta.url);
const SUFFIX = ".tracelab.json";
const MIB = 1024 * 1024;

const files = (existsSync(RECORDINGS_DIR) ? readdirSync(RECORDINGS_DIR) : [])
  .filter((name) => name.endsWith(SUFFIX))
  .sort();

function raw(id: string): Buffer {
  return readFileSync(new URL(`${id}${SUFFIX}`, RECORDINGS_DIR));
}

function recording(id: string): TraceRecording {
  return parseRecording(raw(id).toString("utf8"));
}

describe("bundled preset recordings", () => {
  it("bundles exactly one recording per preset", () => {
    const ids = files.map((name) => name.slice(0, -SUFFIX.length));
    expect(ids).toEqual(PRESETS.map((p) => p.id).sort());
  });

  it("every recording passes the strict parser and matches its preset", () => {
    for (const preset of PRESETS) {
      const parsed = recording(preset.id);
      expect(parsed.preset_id, preset.id).toBe(preset.id);
      expect(parsed.sources, `${preset.id} was edited without make demo-recordings`).toEqual([{ name: DEFAULT_SOURCE_NAME, code: preset.code }]);
      expect(parsed.stdin, preset.id).toBe(preset.stdin ?? null);
      expect(parsed.status, preset.id).toBe("completed");
      expect(parsed.terminal?.event, preset.id).toBe("completed");
      expect(parsed.trace_mode, preset.id).toBe("into");
    }
  });

  it("stays within the size budget", () => {
    let rawTotal = 0;
    let gzipTotal = 0;
    for (const preset of PRESETS) {
      const bytes = raw(preset.id);
      expect(bytes.byteLength, preset.id).toBeLessThanOrEqual(6 * MIB);
      rawTotal += bytes.byteLength;
      gzipTotal += gzipSync(bytes).byteLength;
    }
    expect(rawTotal).toBeLessThanOrEqual(16 * MIB);
    expect(gzipTotal).toBeLessThanOrEqual(384 * 1024);
  });

  it("the showcase exercises every visualizer without a warning", () => {
    const showcase = recording("showcase-demo");
    const frames = showcase.frames;
    const arrays = frames.flatMap((f) => f.arrays);
    expect(frames.filter((f) => f.memory_warnings.length > 0)).toEqual([]);
    expect(arrays.some((a) => a.dimensions?.length === 2)).toBe(true);
    expect(Math.max(...frames.map((f) => f.call_stack.length))).toBeGreaterThanOrEqual(4);
    expect(arrays.some((a) => a.frame_depth >= 1)).toBe(true);
    expect(frames.some((f) => f.graph.nodes.some((n) => n.is_freed))).toBe(true);
    const terminal = showcase.terminal;
    expect(terminal?.event === "completed" ? terminal.exit_code : undefined).toBe(0);
  });

  it("the hazard preset still carries live memory warnings", () => {
    const frames = recording("leak-and-uaf").frames;
    expect(frames.filter((f) => f.memory_warnings.length > 0).length).toBeGreaterThanOrEqual(1);
  });

  it("the hazard preset carries a live leak", () => {
    const frames = recording("leak-and-uaf").frames;
    expect(frames.some((f) => f.memory_warnings.some((w) => w.kind === "leak"))).toBe(true);
    expect(frames.every((f) => f.heap !== null)).toBe(true);
  });

  it("every recording was made with the current wire schema, not upgraded on import", () => {
    for (const name of files) {
      const payload = JSON.parse(readFileSync(new URL(name, RECORDINGS_DIR), "utf8")) as { schema_version: unknown; frames: { schema_version: unknown }[] };
      expect(payload.schema_version, name).toBe(SCHEMA_VERSION);
      expect(payload.frames.every((f) => f.schema_version === SCHEMA_VERSION), name).toBe(true);
    }
  });
});
