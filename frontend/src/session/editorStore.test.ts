import { afterEach, describe, expect, it } from "vitest";
import { markdownText } from "../features/editor/markdown";
import { editorStore } from "./editorStore";

describe("editor requests", () => {
  it("issues a fresh reveal for every jump, even to the same line", () => {
    editorStore.getState().revealLine(12, "error");
    const first = editorStore.getState().reveal;
    editorStore.getState().revealLine(12, "error");
    const second = editorStore.getState().reveal;
    expect(first).toMatchObject({ line: 12, tone: "error" });
    expect(second?.nonce).toBe((first?.nonce ?? 0) + 1);
  });

  it("remembers the editor cursor as a source location", () => {
    editorStore.getState().setCursor({ file: "main.c", line: 9 });
    expect(editorStore.getState().cursor).toEqual({ file: "main.c", line: 9 });
    editorStore.getState().setCursor(null);
    expect(editorStore.getState().cursor).toBeNull();
  });

  it("ignores lines that cannot exist", () => {
    const before = editorStore.getState().reveal;
    editorStore.getState().revealLine(0);
    editorStore.getState().revealLine(2.5);
    expect(editorStore.getState().reveal).toBe(before);
  });
});

describe("markdownText", () => {
  it("escapes Markdown in Valgrind messages", () => {
    expect(markdownText("32 (16 direct, 16 indirect) bytes in *1* block_s")).toBe("32 \\(16 direct, 16 indirect\\) bytes in \\*1\\* block\\_s");
  });
});

describe("heat mode", () => {
  afterEach(() => {
    editorStore.getState().setHeatAvailable("allocations", false);
    editorStore.getState().setHeatAvailable("cpu", false);
  });

  it("setHeatMode toggles and falls back when allocations are unavailable", () => {
    const store = editorStore.getState();
    store.setHeatAvailable("allocations", true);
    expect(editorStore.getState().heatMode).toBe("execution");
    store.setHeatMode("allocations");
    expect(editorStore.getState().heatMode).toBe("allocations");
    store.setHeatMode("execution");
    expect(editorStore.getState().heatMode).toBe("execution");
    store.setHeatMode("allocations");
    store.setHeatAvailable("allocations", false);
    expect(editorStore.getState().heatMode).toBe("execution");
    store.setHeatMode("allocations");
    expect(editorStore.getState().heatMode).toBe("execution");
  });

  it("ignores CPU heat while unavailable and falls back when it is lost while shown", () => {
    const store = editorStore.getState();
    store.setHeatMode("cpu");
    expect(editorStore.getState().heatMode).toBe("execution");
    store.setHeatAvailable("cpu", true);
    store.setHeatMode("cpu");
    expect(editorStore.getState().heatMode).toBe("cpu");
    store.setHeatAvailable("cpu", false);
    expect(editorStore.getState().heatMode).toBe("execution");
  });

  it("losing one source leaves another one shown", () => {
    const store = editorStore.getState();
    store.setHeatAvailable("allocations", true);
    store.setHeatAvailable("cpu", true);
    store.setHeatMode("allocations");
    store.setHeatAvailable("cpu", false);
    expect(editorStore.getState().heatMode).toBe("allocations");
    expect(editorStore.getState().heatAvailable).toEqual({ allocations: true, cpu: false });
  });
});
