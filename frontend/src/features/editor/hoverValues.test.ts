import { describe, expect, it } from "vitest";
import quicksortSource from "../../presets/c/quicksort.c?raw";
import { lexC } from "../../lib/cLexer";
import { scopeAt } from "../../session/frames";
import { arraySnapshot, snapshot } from "../../test/builders";
import { codeBlocks } from "./codeBlocks";
import { arraysAtDepth, hoverMarkdown, makeHoverResolver, scopeForLine } from "./hoverValues";

const blocks = codeBlocks(lexC(quicksortSource));
const frame = snapshot(9, {
  line: 14,
  call_stack: ["main", "quick_sort", "quick_sort", "partition"],
  arrays: [arraySnapshot("arr", [38, 27, 43], { frame_depth: 3 }), arraySnapshot("data", [1, 2, 3], { frame_depth: 0 })],
  stack_frames: {
    locals: { pivot: 19, j: 2 },
    hazards: {},
    callers: [
      { depth: 0, function: "main", line: 33, locals: {}, hazards: {} },
      { depth: 1, function: "quick_sort", line: 26, locals: { low: 0, high: 7, p: 3 }, hazards: {} },
      { depth: 2, function: "quick_sort", line: 25, locals: { low: 4, high: 7 }, hazards: {} },
    ],
  },
});

describe("hover values", () => {
  it("resolves the innermost activation of the hovered line's function, or the picked caller", () => {
    expect(scopeForLine(frame, null, blocks, 26)?.depth).toBe(2);
    expect(scopeForLine(frame, { depth: 1, func: "quick_sort" }, blocks, 26)?.depth).toBe(1);
    expect(scopeForLine(frame, { depth: 1, func: "quick_sort" }, blocks, 14)?.depth).toBe(3);
    expect(scopeForLine(frame, null, blocks, 5)).toBeNull(); // swap() is not on the stack
    expect(scopeForLine(frame, null, blocks, 22)).toBeNull(); // file scope
  });

  it("selects the arrays a frame owns", () => {
    expect(arraysAtDepth(frame, 3).map((a) => a.name)).toEqual(["arr"]);
    expect(arraysAtDepth(frame, 0).map((a) => a.name)).toEqual(["data"]);
  });

  it("renders values, arrays and hazards, and ignores members and unknown words", () => {
    const leaf = scopeAt(frame, 3)!;
    expect(hoverMarkdown("pivot", leaf, [])).toContain("**pivot** = 19");
    expect(hoverMarkdown("pivot", leaf, [])).toContain("partition");
    expect(hoverMarkdown("arr", leaf, [arraySnapshot("arr", [1, 2])])).toContain("1, 2");
    const resolve = makeHoverResolver(frame, null, blocks)!;
    expect(resolve(14, "pivot", true)).toBeNull();
    expect(resolve(14, "nothing", false)).toBeNull();
    expect(resolve(26, "low", false)).toContain("= 4");
    expect(makeHoverResolver(frame, { depth: 1, func: "quick_sort" }, blocks)!(26, "low", false)).toContain("= 0");
    expect(makeHoverResolver(null, null, blocks)).toBeNull();
  });

  it("caps long arrays at sixteen elements", () => {
    const leaf = scopeAt(frame, 3)!;
    const md = hoverMarkdown("big", leaf, [arraySnapshot("big", Array.from({ length: 20 }, (_, i) => i))]);
    expect(md).toContain("15");
    expect(md).not.toContain("16, ");
    expect(md).toContain("…");
  });

  it("adds the hazard of an unsafe local", () => {
    const scope = { ...scopeAt(frame, 3)!, locals: { p: "0x405030" }, hazards: { p: { kind: "dangling" as const, address: "0x405030", freed_via: "free" as const, line: null, expression: null } } };
    const md = hoverMarkdown("p", scope, []);
    expect(md).toContain("dangling");
    expect(md).toContain("0x405030");
  });
});
