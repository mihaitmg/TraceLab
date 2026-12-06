import { describe, expect, it } from "vitest";
import { type LineEdit, linesInFile, matchLocations, normalizeBreakpoints, normalizeLines, remapLines, toggleLine, toggleLocation, withLines } from "./breakpoints";
import { singleSourceMapper } from "./sourceFiles";

describe("breakpoints", () => {
  it("normalizes lines", () => {
    expect(normalizeLines([3, 3, 0, -1, 2.5, "4", 9, 1], 8)).toEqual([1, 3]);
    expect(normalizeLines([12, 2])).toEqual([2, 12]);
  });

  it("normalizes persisted breakpoints and drops garbage", () => {
    expect(normalizeBreakpoints([{ file: "main.c", line: 4 }, { file: "", line: 2 }, { line: 3 }, { file: "main.c", line: 4 }, null])).toEqual([{ file: "main.c", line: 4 }]);
    expect(normalizeBreakpoints("nope")).toEqual([]);
  });

  it("toggles and replaces lines per file", () => {
    expect(toggleLine([2, 5], 5)).toEqual([2]);
    expect(toggleLine([2], 4)).toEqual([2, 4]);
    const bps = [
      { file: "a.c", line: 1 },
      { file: "main.c", line: 2 },
    ];
    expect(linesInFile(withLines(bps, "main.c", [7, 3]), "main.c")).toEqual([3, 7]);
    expect(linesInFile(withLines(bps, "main.c", [7, 3]), "a.c")).toEqual([1]);
  });

  it("toggles one location without touching other files", () => {
    const bps = [{ file: "a.c", line: 1 }];
    const added = toggleLocation(bps, { file: "main.c", line: 6 });
    expect(linesInFile(added, "main.c")).toEqual([6]);
    expect(linesInFile(toggleLocation(added, { file: "main.c", line: 6 }), "main.c")).toEqual([]);
    expect(linesInFile(toggleLocation(added, { file: "main.c", line: 6 }), "a.c")).toEqual([1]);
  });

  it("matches frames through the file mapper", () => {
    const m = matchLocations([{ file: "main.c", line: 4 }], singleSourceMapper("main.c"));
    expect(m({ call_stack: ["main"], line: 4, source_file: "target.c" })).toBe(true);
    expect(m({ call_stack: ["main"], line: 5, source_file: "target.c" })).toBe(false);
  });

  it("matches nothing in a file without breakpoints", () => {
    const m = matchLocations([{ file: "other.c", line: 4 }], singleSourceMapper("main.c"));
    expect(m({ call_stack: ["main"], line: 4, source_file: "target.c" })).toBe(false);
  });

  describe("remapLines (breakpoints follow edits)", () => {
    // Old document: line n has n + 3 characters, so its max column is n + 4.
    const maxColumn = (line: number) => line + 4;
    const edit = (sL: number, sC: number, eL: number, eC: number, text: string): LineEdit => ({
      range: { startLineNumber: sL, startColumn: sC, endLineNumber: eL, endColumn: eC },
      text,
    });

    it("moves a breakpoint down when a line is inserted above it", () => {
      expect(remapLines([15, 3], [edit(14, maxColumn(14), 14, maxColumn(14), "\n")], maxColumn)).toEqual([3, 16]);
    });

    it("moves a breakpoint down with its text when Enter is pressed at the start of its line", () => {
      expect(remapLines([15], [edit(15, 1, 15, 1, "\n")], maxColumn)).toEqual([16]);
    });

    it("keeps a breakpoint when its line is split after its first character", () => {
      expect(remapLines([15], [edit(15, 5, 15, 5, "\n\n")], maxColumn)).toEqual([15]);
    });

    it("keeps lines through edits that stay on one line", () => {
      expect(remapLines([4, 9], [edit(4, 2, 4, 6, "xyz")], maxColumn)).toEqual([4, 9]);
    });

    it("drops the breakpoint of a deleted line and shifts the ones below", () => {
      expect(remapLines([16, 18], [edit(16, 1, 17, 1, "")], maxColumn)).toEqual([17]);
    });

    it("drops the breakpoint of a deleted last line", () => {
      expect(remapLines([9, 10], [edit(9, maxColumn(9), 10, maxColumn(10), "")], maxColumn)).toEqual([9]);
    });

    it("drops every breakpoint inside a deleted block and keeps the surviving neighbours", () => {
      expect(remapLines([9, 10, 11, 12, 13], [edit(10, 1, 13, 1, "")], maxColumn)).toEqual([9, 10]);
    });

    it("merges a joined line's breakpoint into the line it joined", () => {
      expect(remapLines([16], [edit(15, maxColumn(15), 16, 1, "")], maxColumn)).toEqual([15]);
    });

    it("applies several edits of one change in document order, whatever order they arrive in", () => {
      const edits = [edit(2, 1, 2, 1, "\n"), edit(8, maxColumn(8), 8, maxColumn(8), "\n")];
      expect(remapLines([2, 5, 9], edits, maxColumn)).toEqual([3, 6, 11]);
      expect(remapLines([2, 5, 9], [...edits].reverse(), maxColumn)).toEqual([3, 6, 11]);
    });

    it("drops everything when the whole document is replaced", () => {
      expect(remapLines([1, 4, 10], [edit(1, 1, 10, maxColumn(10), "int main(void) {}\n")], maxColumn)).toEqual([]);
    });
  });
});
