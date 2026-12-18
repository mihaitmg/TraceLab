import { describe, expect, it } from "vitest";
import type { LineEdit } from "./breakpoints";
import { normalizeWindow, remapWindow } from "./windowLines";

const insertAbove = (line: number): LineEdit => ({
  range: {
    startLineNumber: line,
    startColumn: 1,
    endLineNumber: line,
    endColumn: 1,
  },
  text: "int extra;\n",
});
const deleteLine = (line: number): LineEdit => ({
  range: {
    startLineNumber: line,
    startColumn: 1,
    endLineNumber: line + 1,
    endColumn: 1,
  },
  text: "",
});
const wide = () => 80;

describe("recording window lines", () => {
  it("moves the bounds when a line is inserted above them", () => {
    const window = { start: { line: 5, hit: 3 }, stop: { line: 9, hit: 1 } };
    expect(remapWindow(window, [insertAbove(2)], wide)).toEqual({
      start: { line: 6, hit: 3 },
      stop: { line: 10, hit: 1 },
    });
  });

  it("drops a bound whose line is deleted, and the window once both are gone", () => {
    const window = { start: { line: 5, hit: 1 }, stop: { line: 9, hit: 1 } };
    expect(remapWindow(window, [deleteLine(5)], wide)).toEqual({
      start: null,
      stop: { line: 8, hit: 1 },
    });
    expect(
      remapWindow(
        { start: { line: 5, hit: 1 }, stop: null },
        [deleteLine(5)],
        wide,
      ),
    ).toBeNull();
    expect(remapWindow(null, [insertAbove(1)], wide)).toBeNull();
  });

  it("reads a persisted window defensively", () => {
    expect(normalizeWindow({ start: { line: 4 } })).toEqual({
      start: { line: 4, hit: 1 },
      stop: null,
    });
    expect(normalizeWindow({ start: { line: 0 }, stop: "x" })).toBeNull();
    expect(normalizeWindow(undefined)).toBeNull();
    // Past the backend's cap a rerun would be refused: fall back to the first hit.
    expect(normalizeWindow({ start: { line: 4, hit: 1_000_001 } })).toEqual({
      start: { line: 4, hit: 1 },
      stop: null,
    });
  });
});
