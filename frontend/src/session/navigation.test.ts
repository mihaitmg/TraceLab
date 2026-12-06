import { describe, expect, it } from "vitest";
import { framesWithDepths, snapshot, trail } from "../test/builders";
import {
  arrivalFlags,
  breakpointHits,
  clampIndex,
  continueIndex,
  type FrameMatcher,
  reverseContinueIndex,
  runToIndex,
  stdoutUpTo,
  stepBackIndex,
  stepIntoIndex,
  stepOutIndex,
  stepOverIndex,
} from "./navigation";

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

const onLines =
  (...lines: number[]): FrameMatcher =>
  (f) =>
    lines.includes(f.line);

const REC = trail([
  ["main", 33], // 0 first stop
  ["main>qs", 24], // 1 call
  ["main>qs", 25], // 2
  ["main>qs>part", 11], // 3 call
  ["main>qs>part", 20], // 4
  ["main>qs", 25], // 5 return mid-line: not an arrival
  ["main>qs", 26], // 6
  ["main>qs>qs", 24], // 7 recursive call
  ["main>qs", 27], // 8 return landing on a new line: arrival
]);

describe("breakpoint navigation", () => {
  it("marks arrivals: calls, new lines, recursion; not mid-line returns", () => {
    expect(arrivalFlags(REC)).toEqual([true, true, true, true, true, false, true, true, true]);
  });

  it("treats another function at the same depth as a new activation", () => {
    expect(
      arrivalFlags(
        trail([
          ["main", 5],
          ["main>f", 2],
          ["main>g", 2],
        ]),
      ),
    ).toEqual([true, true, true]);
  });

  it("counts a line seen twice in a row by one activation once", () => {
    expect(
      arrivalFlags(
        trail([
          ["main", 7],
          ["main", 7],
        ]),
      ),
    ).toEqual([true, false]);
  });

  it("forgets a returned activation, so a fresh call at the same depth arrives", () => {
    expect(
      arrivalFlags(
        trail([
          ["main>f", 2],
          ["main", 9],
          ["main>f", 2],
        ]),
      ),
    ).toEqual([true, true, true]);
  });

  it("lists breakpoint hits", () => {
    expect(breakpointHits(REC, onLines(24))).toEqual([1, 7]);
    expect(breakpointHits(REC, onLines(25))).toEqual([2]);
  });

  it("continues to the next hit, else to the last frame", () => {
    expect(continueIndex(REC, 1, onLines(24))).toBe(7);
    expect(continueIndex(REC, 7, onLines(24))).toBe(8);
    expect(continueIndex(REC, 3, onLines(25))).toBe(8);
    expect(continueIndex([], 0, onLines(1))).toBe(0);
  });

  it("reverse-continues to the previous hit, else to the first frame", () => {
    expect(reverseContinueIndex(REC, 7, onLines(24))).toBe(1);
    expect(reverseContinueIndex(REC, 1, onLines(24))).toBe(0);
  });

  it("runs to the next arrival at a location, or reports none", () => {
    expect(runToIndex(REC, 0, onLines(26))).toBe(6);
    expect(runToIndex(REC, 6, onLines(26))).toBeNull();
    expect(runToIndex(REC, 2, onLines(25))).toBeNull();
    expect(runToIndex([], 0, onLines(26))).toBeNull();
  });
});
