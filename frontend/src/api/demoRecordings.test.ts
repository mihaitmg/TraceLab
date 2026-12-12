import { describe, expect, it, vi } from "vitest";
import { completed, snapshot } from "../test/builders";
import { fetchPresetRecording, presetRecordingUrl } from "./demoRecordings";
import { buildRecording, MAX_RECORDING_BYTES, RecordingError, serializeRecording } from "./recording";

const recording = buildRecording({
  sources: [{ name: "main.c", code: "int main(void) { return 0; }" }],
  stdin: null,
  presetId: "avl-rotations",
  traceMode: "into",
  window: null,
  status: "completed",
  frames: [snapshot(0), snapshot(1)],
  terminal: completed(2),
  now: new Date("2026-12-06T00:00:00Z"),
});

function respondWith(response: Response) {
  return vi.fn((_url: string, _init?: RequestInit) => Promise.resolve(response));
}

describe("presetRecordingUrl", () => {
  it("resolves under the site root", () => {
    expect(presetRecordingUrl("avl-rotations", "/")).toBe("/recordings/avl-rotations.tracelab.json");
  });

  it("resolves under a Pages project subpath", () => {
    expect(presetRecordingUrl("avl-rotations", "/TraceLab/")).toBe("/TraceLab/recordings/avl-rotations.tracelab.json");
  });

  it("encodes the preset id", () => {
    expect(presetRecordingUrl("a b", "/")).toBe("/recordings/a%20b.tracelab.json");
  });
});

describe("fetchPresetRecording", () => {
  it("parses a downloaded recording", async () => {
    const fetch = respondWith(new Response(serializeRecording(recording), { status: 200 }));
    const controller = new AbortController();

    await expect(fetchPresetRecording("avl-rotations", { fetch, signal: controller.signal, base: "/TraceLab/" })).resolves.toEqual(recording);
    expect(fetch).toHaveBeenCalledWith("/TraceLab/recordings/avl-rotations.tracelab.json", { signal: controller.signal });
  });

  it("names the HTTP status of a missing recording", async () => {
    const fetch = respondWith(new Response("not found", { status: 404 }));

    const failure = fetchPresetRecording("avl-rotations", { fetch, base: "/" });
    await expect(failure).rejects.toBeInstanceOf(RecordingError);
    await expect(failure).rejects.toThrow("Could not download the recorded trace of the “avl-rotations” example (HTTP 404).");
  });

  it("names the network failure", async () => {
    const fetch = vi.fn(() => Promise.reject(new TypeError("Failed to fetch")));

    const failure = fetchPresetRecording("dijkstra", { fetch, base: "/" });
    await expect(failure).rejects.toBeInstanceOf(RecordingError);
    await expect(failure).rejects.toThrow("Could not download the recorded trace of the “dijkstra” example (Failed to fetch).");
  });

  it("refuses an oversized download before reading it", async () => {
    const response = new Response("{}", { status: 200, headers: { "Content-Length": String(MAX_RECORDING_BYTES + 1) } });
    const text = vi.spyOn(response, "text");

    await expect(fetchPresetRecording("avl-rotations", { fetch: respondWith(response), base: "/" })).rejects.toThrow("This recording is larger than 64 MiB.");
    expect(text).not.toHaveBeenCalled();
  });

  it("applies the strict parser", async () => {
    const fetch = respondWith(new Response("{ truncated", { status: 200 }));

    await expect(fetchPresetRecording("avl-rotations", { fetch, base: "/" })).rejects.toThrow(new RecordingError("This file is not valid JSON."));
  });

  it("passes an abort through unchanged", async () => {
    const abort = new DOMException("The operation was aborted.", "AbortError");
    const fetch = vi.fn(() => Promise.reject(abort));

    await expect(fetchPresetRecording("avl-rotations", { fetch, base: "/" })).rejects.toBe(abort);
  });
});
