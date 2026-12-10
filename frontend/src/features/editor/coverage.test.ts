import { describe, expect, it } from "vitest";
import { lexC } from "../../lib/cLexer";
import { singleSourceMapper } from "../../session/sourceFiles";
import { trail } from "../../test/builders";
import { codeBlocks } from "./codeBlocks";
import { heatTooltip, lineHeat, unreachedFor } from "./coverage";

const FR = trail([
  ["main", 3],
  ["main", 4],
  ["main", 3],
  ["main", 4],
  ["main", 5],
]);
const one = singleSourceMapper("main.c");

describe("lineHeat", () => {
  it("counts stops per line up to the cursor, levelled against the whole recording", () => {
    expect(lineHeat(FR, 2, "main.c", one)).toEqual([
      { line: 3, soFar: 2, total: 2, level: 5, tooltip: "Line 3 · 2 stops so far · 2 in the recording" },
      { line: 4, soFar: 1, total: 2, level: 4, tooltip: "Line 4 · 1 stop so far · 2 in the recording" },
    ]);
    expect(lineHeat(FR, 99, "main.c", one).at(-1)).toEqual({ line: 5, soFar: 1, total: 1, level: 4, tooltip: "Line 5 · 1 stop so far · 1 in the recording" });
    expect(lineHeat(FR, -1, "main.c", one)).toEqual([]);
    expect(lineHeat([], 0, "main.c", one)).toEqual([]);
  });

  it("keeps other files out of a buffer's heat", () => {
    const mixed = [...trail([["main", 3]], "a.c"), ...trail([["main", 3]], "b.c")];
    expect(lineHeat(mixed, 1, "a.c", (f) => f)).toEqual([{ line: 3, soFar: 1, total: 1, level: 5, tooltip: "Line 3 · 1 stop so far · 1 in the recording" }]);
  });

  it("never drops a visited line below the first level", () => {
    const hot = trail([...Array.from({ length: 500 }, () => ["main", 7] as const), ["main", 8]]);
    expect(lineHeat(hot, 500, "main.c", one).find((h) => h.line === 8)?.level).toBe(1);
  });
});

describe("heatTooltip", () => {
  it("words tooltips", () => {
    expect(heatTooltip({ line: 3, soFar: 2, total: 9 })).toBe("Line 3 · 2 stops so far · 9 in the recording");
    expect(heatTooltip({ line: 4, soFar: 1, total: 1 })).toBe("Line 4 · 1 stop so far · 1 in the recording");
  });
});

describe("unreachedFor", () => {
  it("dims only finished recordings of the source on screen", () => {
    const base = { live: false, frames: FR, recordedCode: "x", code: "x", file: "main.c", toBuffer: one, blocks: codeBlocks(lexC("int f() {\n  a;\n}\n")) };
    expect(unreachedFor(base)).toEqual([{ startLine: 2, endLine: 2 }]);
    expect(unreachedFor({ ...base, live: true })).toEqual([]);
    expect(unreachedFor({ ...base, code: "y" })).toEqual([]);
    expect(unreachedFor({ ...base, recordedCode: null })).toEqual([]);
    expect(unreachedFor({ ...base, frames: [] })).toEqual([]);
  });

  it("counts only stops recorded in the buffer's file", () => {
    const base = { live: false, frames: trail([["main", 2]], "lib.c"), recordedCode: "x", code: "x", file: "main.c", toBuffer: (f: string) => f, blocks: codeBlocks(lexC("int f() {\n  a;\n}\n")) };
    expect(unreachedFor(base)).toEqual([{ startLine: 2, endLine: 2 }]);
  });
});
