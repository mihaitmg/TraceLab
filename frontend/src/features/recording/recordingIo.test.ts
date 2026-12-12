import { act } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { buildRecording, MAX_RECORDING_BYTES, RecordingError, recordingFileName, type TraceRecording } from "../../api/recording";
import { defaultPreset } from "../../presets";
import { traceStore } from "../../session/traceStore";
import { workspaceStore } from "../../session/workspaceStore";
import { completed, snapshot } from "../../test/builders";
import { currentRecording, downloadRecording, importRecording, readRecordingFile, REPLACE_CODE_MESSAGE } from "./recordingIo";

const NOW = new Date("2026-12-06T09:05:03Z");
const RECORDED = "int main(void) { return 0; }";

function recording(overrides: Partial<TraceRecording> = {}): TraceRecording {
  return {
    ...buildRecording({
      sources: [{ name: "prog.c", code: RECORDED }],
      stdin: "4\n",
      presetId: null,
      traceMode: "into",
      window: null,
      status: "completed",
      frames: [snapshot(0), snapshot(1)],
      terminal: completed(2),
      now: NOW,
    }),
    ...overrides,
  };
}

function finishedRun(code: string, frames = 2) {
  act(() => {
    traceStore.setState({
      status: "completed",
      frames: Array.from({ length: frames }, (_, i) => snapshot(i)),
      lastRequest: { action: "start", code, stdin: null, trace_mode: "over" },
      terminal: completed(frames),
      completion: completed(frames),
    });
  });
}

const preset = defaultPreset();

beforeEach(() => {
  workspaceStore.setState({ code: "int other;", stdin: "", presetId: null, sourceName: "main.c", breakpoints: [{ file: "main.c", line: 3 }] });
});

afterEach(() => {
  act(() => {
    traceStore.getState().reset();
  });
  vi.restoreAllMocks();
});

describe("currentRecording", () => {
  it("is null without a finished recording", () => {
    const workspace = workspaceStore.getState();
    expect(currentRecording(traceStore.getState(), workspace, NOW)).toBeNull();
    finishedRun("x", 0);
    expect(currentRecording(traceStore.getState(), workspace, NOW)).toBeNull();
    finishedRun("x");
    act(() => {
      traceStore.setState({ status: "streaming" });
    });
    expect(currentRecording(traceStore.getState(), workspace, NOW)).toBeNull();
    act(() => {
      traceStore.setState({ status: "completed", lastRequest: null });
    });
    expect(currentRecording(traceStore.getState(), workspace, NOW)).toBeNull();
  });

  it("records the traced source under the buffer name, with the preset only while the editor holds it", () => {
    finishedRun(preset.code);
    const ws = { code: preset.code, presetId: preset.id, sourceName: "algo.c" };
    const rec = currentRecording(traceStore.getState(), ws, NOW);
    expect(rec).toMatchObject({
      sources: [{ name: "algo.c", code: preset.code }],
      preset_id: preset.id,
      trace_mode: "over",
      status: "completed",
      terminal: completed(2),
      created_at: NOW.toISOString(),
    });
    expect(rec?.frames).toHaveLength(2);
    expect(currentRecording(traceStore.getState(), { ...ws, code: "edited" }, NOW)?.preset_id).toBeNull();
  });
});

describe("readRecordingFile", () => {
  it("refuses an oversized file without reading it", async () => {
    const text = vi.fn(() => Promise.resolve(""));
    await expect(readRecordingFile({ size: MAX_RECORDING_BYTES + 1, text })).rejects.toThrow(new RecordingError("This recording is larger than 64 MiB."));
    expect(text).not.toHaveBeenCalled();
  });

  it("parses the file's text", async () => {
    const rec = recording();
    await expect(readRecordingFile({ size: 10, text: () => Promise.resolve(JSON.stringify(rec)) })).resolves.toEqual(rec);
  });
});

describe("importRecording", () => {
  it("opens single-file recordings only", () => {
    const rec = recording({ sources: [{ name: "a.c", code: "" }, { name: "b.c", code: "" }] });
    expect(() => importRecording(rec, () => true)).toThrow(new RecordingError("This recording has 2 source files; this TraceLab opens single-file recordings only."));
    expect(traceStore.getState().frames).toHaveLength(0);
  });

  it("asks before replacing the user's own code, and changes nothing when refused", () => {
    const confirm = vi.fn(() => false);
    expect(importRecording(recording(), confirm)).toBe(false);
    expect(confirm).toHaveBeenCalledWith(REPLACE_CODE_MESSAGE);
    expect(workspaceStore.getState().code).toBe("int other;");
    expect(workspaceStore.getState().breakpoints).toHaveLength(1);
    expect(traceStore.getState().frames).toHaveLength(0);
  });

  it("replaces the workspace and loads the trace when confirmed", () => {
    expect(importRecording(recording(), () => true)).toBe(true);
    expect(workspaceStore.getState()).toMatchObject({ code: RECORDED, stdin: "4\n", presetId: null, sourceName: "prog.c", breakpoints: [] });
    expect(traceStore.getState()).toMatchObject({ origin: "import", status: "completed" });
    expect(traceStore.getState().frames).toHaveLength(2);
  });

  it("does not ask when the editor already holds the source or an untouched preset", () => {
    const confirm = vi.fn(() => false);
    workspaceStore.setState({ code: RECORDED, presetId: null });
    expect(importRecording(recording(), confirm)).toBe(true);
    workspaceStore.setState({ code: preset.code, presetId: preset.id });
    expect(importRecording(recording(), confirm)).toBe(true);
    expect(confirm).not.toHaveBeenCalled();
  });

  it("restores the preset of a recording made from an unchanged preset", () => {
    importRecording(recording({ sources: [{ name: "main.c", code: preset.code }], preset_id: preset.id }), () => true);
    expect(workspaceStore.getState().presetId).toBe(preset.id);
    importRecording(recording({ sources: [{ name: "main.c", code: `${preset.code}\n// edited` }], preset_id: preset.id }), () => true);
    expect(workspaceStore.getState().presetId).toBeNull();
  });
});

describe("downloadRecording", () => {
  // jsdom has no object URLs: stub them for this test only.
  afterEach(() => {
    Reflect.deleteProperty(URL, "createObjectURL");
    Reflect.deleteProperty(URL, "revokeObjectURL");
  });

  it("saves the serialized recording under its file name", () => {
    const createObjectURL = vi.fn((blob: Blob) => {
      expect(blob.type).toBe("application/json");
      return "blob:recording";
    });
    Object.defineProperty(URL, "createObjectURL", { value: createObjectURL, configurable: true });
    Object.defineProperty(URL, "revokeObjectURL", { value: vi.fn(), configurable: true });
    const downloads: { name: string; href: string; attached: boolean }[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      downloads.push({ name: this.download, href: this.href, attached: this.isConnected });
    });
    const rec = recording();
    downloadRecording(rec, document);
    expect(createObjectURL).toHaveBeenCalledOnce();
    expect(downloads).toEqual([{ name: recordingFileName(rec), href: "blob:recording", attached: true }]);
    expect(document.querySelector("a[download]")).toBeNull();
  });
});
