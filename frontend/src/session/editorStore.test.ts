import { describe, expect, it } from "vitest";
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

  it("ignores lines that cannot exist", () => {
    const before = editorStore.getState().reveal;
    editorStore.getState().revealLine(0);
    editorStore.getState().revealLine(2.5);
    expect(editorStore.getState().reveal).toBe(before);
  });
});
