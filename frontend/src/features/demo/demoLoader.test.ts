import { act } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { buildRecording, RecordingError, type TraceRecording } from "../../api/recording";
import { findPreset, type Preset } from "../../presets";
import { traceStore } from "../../session/traceStore";
import { workspaceStore } from "../../session/workspaceStore";
import { completed, snapshot } from "../../test/builders";
import { beginImport } from "../recording/recordingIo";
import { createDemoLoader } from "./demoLoader";

interface Pending {
  presetId: string;
  signal: AbortSignal;
  resolve: (recording: TraceRecording) => void;
  reject: (reason: unknown) => void;
}

function preset(id: string): Preset {
  const found = findPreset(id);
  if (!found) throw new Error(`missing preset ${id}`);
  return found;
}

function recordingOf(id: string, steps: number): TraceRecording {
  return buildRecording({
    sources: [{ name: "main.c", code: preset(id).code }],
    stdin: null,
    presetId: id,
    traceMode: "into",
    window: null,
    status: "completed",
    frames: Array.from({ length: steps }, (_, i) => snapshot(i)),
    terminal: completed(steps),
    now: new Date("2026-12-06T00:00:00Z"),
  });
}

function setup() {
  const pending: Pending[] = [];
  const loader = createDemoLoader({
    fetchRecording: (presetId, signal) =>
      new Promise<TraceRecording>((resolve, reject) => {
        pending.push({ presetId, signal, resolve, reject });
      }),
  });
  const request = (index: number): Pending => {
    const found = pending[index];
    if (!found) throw new Error(`no request #${String(index)}`);
    return found;
  };
  return { loader, request };
}

beforeEach(() => {
  workspaceStore.setState({ code: "int mine;", stdin: "", presetId: null, sourceName: "main.c", breakpoints: [] });
});

afterEach(() => {
  act(() => {
    traceStore.getState().reset();
  });
});

describe("demo recording loader", () => {
  it("loads a preset recording into the editor and the trace", async () => {
    const { loader, request } = setup();
    const done = loader.load("avl-rotations");

    expect(loader.store.getState()).toEqual({ status: "loading", presetId: "avl-rotations" });
    expect(workspaceStore.getState().code).toBe(preset("avl-rotations").code);
    expect(traceStore.getState().frames).toHaveLength(0);

    request(0).resolve(recordingOf("avl-rotations", 3));
    await act(() => done);

    expect(workspaceStore.getState()).toMatchObject({ presetId: "avl-rotations", code: preset("avl-rotations").code });
    expect(traceStore.getState()).toMatchObject({ origin: "import", status: "completed" });
    expect(traceStore.getState().frames).toHaveLength(3);
    expect(loader.store.getState()).toEqual({ status: "ready", presetId: "avl-rotations" });
  });

  it("ignores a superseded fetch", async () => {
    const { loader, request } = setup();
    const first = loader.load("avl-rotations");
    const second = loader.load("dijkstra");

    expect(request(0).signal.aborted).toBe(true);
    expect(request(1).signal.aborted).toBe(false);
    request(1).resolve(recordingOf("dijkstra", 4));
    request(0).resolve(recordingOf("avl-rotations", 2));
    await act(() => Promise.all([first, second]));

    expect(traceStore.getState().frames).toHaveLength(4);
    expect(workspaceStore.getState().presetId).toBe("dijkstra");
    expect(loader.store.getState()).toEqual({ status: "ready", presetId: "dijkstra" });
  });

  it("ignores the abort of a superseded fetch", async () => {
    const { loader, request } = setup();
    const first = loader.load("avl-rotations");
    const second = loader.load("dijkstra");

    request(0).reject(new DOMException("The operation was aborted.", "AbortError"));
    await act(() => first);

    expect(traceStore.getState().failure).toBeNull();
    expect(loader.store.getState()).toEqual({ status: "loading", presetId: "dijkstra" });
    request(1).resolve(recordingOf("dijkstra", 1));
    await act(() => second);
    expect(loader.store.getState().status).toBe("ready");
  });

  it("reports a failed fetch", async () => {
    const { loader, request } = setup();
    const done = loader.load("avl-rotations");
    const message = "Could not download the recorded trace of the “avl-rotations” example (HTTP 404).";

    request(0).reject(new RecordingError(message));
    await act(() => done);

    expect(traceStore.getState().failure?.detail).toBe(message);
    expect(traceStore.getState().frames).toHaveLength(0);
    expect(workspaceStore.getState()).toMatchObject({ presetId: "avl-rotations", code: preset("avl-rotations").code });
    expect(loader.store.getState()).toEqual({ status: "failed", presetId: "avl-rotations" });
  });

  it("rethrows unexpected errors without leaving the demo loading", async () => {
    const { loader, request } = setup();
    const done = loader.load("avl-rotations");
    const bug = new Error("unexpected");

    request(0).reject(bug);

    await expect(done).rejects.toBe(bug);
    expect(loader.store.getState()).toEqual({ status: "failed", presetId: "avl-rotations" });
  });

  it("gives way to a file import started while it downloads", async () => {
    const { loader, request } = setup();
    const done = loader.load("avl-rotations");

    beginImport();
    expect(request(0).signal.aborted).toBe(true);
    request(0).resolve(recordingOf("avl-rotations", 3));
    await act(() => done);

    expect(traceStore.getState().frames).toHaveLength(0);
    expect(loader.store.getState()).toEqual({ status: "idle", presetId: "avl-rotations" });
  });
});
