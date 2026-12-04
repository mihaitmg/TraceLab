import { describe, expect, it } from "vitest";
import { framesWithDepths, snapshot } from "../test/builders";
import { clampIndex, stdoutUpTo, stepBackIndex, stepIntoIndex, stepOutIndex, stepOverIndex } from "./navigation";

// main → call f1 (depth 2) → f1 calls f2 (depth 3) → back in f1 → back in main
const FRAMES = framesWithDepths([1, 1, 2, 3, 3, 2, 1, 1]);

describe("navigation", () => {
  it("steps into the very next recorded stop", () => {
    expect(stepIntoIndex(FRAMES, 1)).toBe(2);
    expect(stepIntoIndex(FRAMES, 7)).toBe(7);
  });

  it("steps over deeper calls", () => {
    expect(stepOverIndex(FRAMES, 1)).toBe(6);
    expect(stepOverIndex(FRAMES, 2)).toBe(5);
    expect(stepOverIndex(FRAMES, 0)).toBe(1);
  });

  it("lands in the caller when stepping over a return", () => {
    expect(stepOverIndex(FRAMES, 5)).toBe(6);
  });

  it("steps out to the first stop after the function returned", () => {
    expect(stepOutIndex(FRAMES, 3)).toBe(5);
    expect(stepOutIndex(FRAMES, 2)).toBe(6);
  });

  it("clamps to the last received frame when no target exists yet", () => {
    expect(stepOutIndex(FRAMES, 0)).toBe(7);
    expect(stepOverIndex(framesWithDepths([1, 2, 2]), 0)).toBe(2);
  });

  it("steps back and clamps at the start", () => {
    expect(stepBackIndex(FRAMES, 3)).toBe(2);
    expect(stepBackIndex(FRAMES, 0)).toBe(0);
    expect(clampIndex(5, 0)).toBe(0);
  });
});

describe("stdoutUpTo", () => {
  const frames = [snapshot(0), snapshot(1, { stdout_delta: "a=1\n" }), snapshot(2), snapshot(3, { stdout_delta: "b=2\n" })];

  it("replays output produced up to the cursor", () => {
    expect(stdoutUpTo(frames, 0, null)).toBe("");
    expect(stdoutUpTo(frames, 2, null)).toBe("a=1\n");
    expect(stdoutUpTo(frames, 3, null)).toBe("a=1\nb=2\n");
  });

  it("appends the exit flush only at the last frame", () => {
    const done = { stdout_delta: "bye\n" };
    expect(stdoutUpTo(frames, 2, done)).toBe("a=1\n");
    expect(stdoutUpTo(frames, 3, done)).toBe("a=1\nb=2\nbye\n");
  });
});
