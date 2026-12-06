import { describe, expect, it } from "vitest";
import { lexC } from "../../lib/cLexer";
import { codeBlocks, functionAt, unreachedRanges } from "./codeBlocks";

const SRC = [
  "struct Node { int key; };", // 1
  "static int twice(int x) {", // 2
  "    return x * 2;", // 3
  "}", // 4
  "int main(void)", // 5
  "{", // 6
  "    int a[3] = {", // 7
  "        1, 2, 3 };", // 8
  "    char c = '{';", // 9
  "    for (int i = 0; i < 3; i++) {", // 10
  "        if (a[i] > 1) {", // 11
  "            c = 'x';", // 12
  "        } else {", // 13
  "            c = 'y';", // 14
  "        }", // 15
  "    }", // 16
  "    return 0;", // 17
  "}", // 18
].join("\n");

describe("codeBlocks", () => {
  it("finds function bodies and statement blocks, never initializers or struct bodies", () => {
    expect(codeBlocks(lexC(SRC))).toEqual([
      { kind: "function", name: "twice", headerLine: 2, openLine: 2, closeLine: 4 },
      { kind: "function", name: "main", headerLine: 5, openLine: 6, closeLine: 18 },
      { kind: "block", name: null, headerLine: 10, openLine: 10, closeLine: 16 },
      { kind: "block", name: null, headerLine: 11, openLine: 11, closeLine: 13 },
      { kind: "block", name: null, headerLine: 13, openLine: 13, closeLine: 15 },
    ]);
  });

  it("takes a block's header line from its keyword when the brace sits below it", () => {
    const src = ["int f(int n)", "{", "    while (n > 0)", "    {", "        n--;", "    }", "    return n;", "}"].join("\n");
    expect(codeBlocks(lexC(src))).toEqual([
      { kind: "function", name: "f", headerLine: 1, openLine: 2, closeLine: 8 },
      { kind: "block", name: null, headerLine: 3, openLine: 4, closeLine: 6 },
    ]);
  });

  it("ignores compound literals and braces inside return expressions", () => {
    const src = ["struct P f(void) {", "    return (struct P){", "        1, 2 };", "}"].join("\n");
    expect(codeBlocks(lexC(src))).toEqual([{ kind: "function", name: "f", headerLine: 1, openLine: 1, closeLine: 4 }]);
  });

  it("locates the enclosing function, header line included", () => {
    const blocks = codeBlocks(lexC(SRC));
    expect(functionAt(blocks, 3)?.name).toBe("twice");
    expect(functionAt(blocks, 5)?.name).toBe("main");
    expect(functionAt(blocks, 14)?.name).toBe("main");
    expect(functionAt(blocks, 1)).toBeNull();
  });

  it("reports blocks without a stop strictly inside them, merged outermost", () => {
    const blocks = codeBlocks(lexC(SRC));
    expect(unreachedRanges(blocks, new Set([7, 9, 10, 11, 12, 17, 18]))).toEqual([
      { startLine: 3, endLine: 3 },
      { startLine: 14, endLine: 14 },
    ]);
    expect(unreachedRanges(blocks, new Set())).toEqual([
      { startLine: 3, endLine: 3 },
      { startLine: 7, endLine: 17 },
    ]);
    expect(unreachedRanges(codeBlocks(lexC("int f() {\n if (x) {\n }\n g();\n}")), new Set([4]))).toEqual([]);
  });

  it("still dims a block whose only stops are on its brace lines", () => {
    expect(unreachedRanges(codeBlocks(lexC("int f() {\n  a;\n}")), new Set([1, 3]))).toEqual([{ startLine: 2, endLine: 2 }]);
  });

  it("drops unclosed blocks while the user is typing", () => {
    expect(codeBlocks(lexC("int f() {\n if (x) {\n"))).toEqual([]);
  });

  it("survives stray closing braces", () => {
    expect(codeBlocks(lexC("}\nint g(void) {\n    return 1;\n}"))).toEqual([{ kind: "function", name: "g", headerLine: 2, openLine: 2, closeLine: 4 }]);
  });
});
