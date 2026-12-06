import { describe, expect, it } from "vitest";
import { lexC, tokensOnLine } from "../../lib/cLexer";
import { arraySnapshot } from "../../test/builders";
import { formatValue, inlineValueText, type ValueScope } from "./inlineValues";

const line = (src: string) => tokensOnLine(lexC(src), 1);
const scope: ValueScope = { locals: { j: 2, pivot: 19, i: -1, k: 9 }, arrays: [arraySnapshot("arr", [38, 27, 43, 3, 9, 82, 10, 19])] };

describe("inlineValueText", () => {
  it("lists subscripts and names in order of first appearance", () => {
    expect(inlineValueText(line("        if (arr[j] < pivot) {"), scope)).toBe("arr[j] = 43 · j = 2 · pivot = 19");
  });

  it("never lists the base pointer of a subscript as a name", () => {
    expect(inlineValueText(line("if (arr[j] < pivot) {"), { ...scope, locals: { ...scope.locals, arr: "0x7ffd5e1ffdb80" } })).toBe("arr[j] = 43 · j = 2 · pivot = 19");
  });

  it("never reads member names as locals and formats pointers", () => {
    expect(inlineValueText(line("p->next = q;"), { locals: { p: "0x4052a0", q: "0x0", next: 5 }, arrays: [] })).toBe("p = → 0x4052a0 · q = ⏚ NULL");
    expect(inlineValueText(line("s.next = 1;"), { locals: { s: "{...}", next: 5 }, arrays: [] })).toBe("s = {...}");
  });

  it("resolves simple matrix cells and skips computed subscripts", () => {
    const dp = arraySnapshot("dp", [], {
      kind: "matrix",
      rows: [
        [0, 1, 2],
        [3, 4, 5],
      ],
      dimensions: [2, 3],
    });
    expect(inlineValueText(line("dp[i][j] = dp[i-1][j] + 1;"), { locals: { i: 1, j: 1 }, arrays: [dp] })).toBe("dp[i][j] = 4 · i = 1 · j = 1");
  });

  it("resolves numeric subscripts and omits those outside the recorded elements", () => {
    expect(inlineValueText(line("x = arr[k];"), scope)).toBe("k = 9");
    expect(inlineValueText(line("x = arr[2];"), scope)).toBe("arr[2] = 43");
    expect(inlineValueText(line("x = arr[i];"), scope)).toBe("i = -1");
  });

  it("truncates and returns null when nothing is in scope", () => {
    expect(inlineValueText(line("if (arr[j] < pivot) {"), scope, 20)!.length).toBeLessThanOrEqual(20);
    expect(inlineValueText(line("if (arr[j] < pivot) {"), scope, 20)!.endsWith("…")).toBe(true);
    expect(inlineValueText(line("return 0;"), scope)).toBeNull();
  });
});

describe("formatValue", () => {
  it("formats null pointers, addresses and plain values", () => {
    expect(formatValue("0x0")).toBe("⏚ NULL");
    expect(formatValue("0x7ffd5e1ffdb80")).toBe("→ 0x…ffdb80");
    expect(formatValue(-3)).toBe("-3");
    expect(formatValue("∞")).toBe("∞");
  });
});
