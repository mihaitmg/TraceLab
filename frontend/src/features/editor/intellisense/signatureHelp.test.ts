import { describe, expect, it } from "vitest";
import { lexC } from "../../../lib/cLexer";
import doublySource from "../../../presets/c/doubly_list.c?raw";
import { withCursor } from "../../../test/cursor";
import { activeCall } from "./callContext";
import { signatureHelpAt, type SignatureRequest } from "./signatureHelp";

function call(src: string) {
  const { code, line, column } = withCursor(src);
  const found = activeCall(lexC(code), { line, column });
  return found ? [found.callee, found.argIndex] : null;
}

describe("activeCall", () => {
  it.each([
    ["memcpy(dst, get_src(a, b), n‸", ["memcpy", 2]],
    ["memcpy(dst, get_src(a, ‸", ["get_src", 1]],
    ['printf("a, b (c", x, ‸', ["printf", 2]],
    ["printf(\"%c\", ',', ‸", ["printf", 2]],
    ["foo(/* a, b */ x, ‸", ["foo", 1]],
    ["foo(m[i][j], ‸", ["foo", 1]],
    ["foo((a, b), ‸", ["foo", 1]],
    ["foo(1 + (2 * ‸", ["foo", 0]],
    ["foo(a, b) + bar(‸", ["bar", 0]],
    ["snprintf(buf,\n         sizeof buf,\n         ‸", ["snprintf", 2]],
    ["foo((struct P){1, 2}, ‸", ["foo", 1]],
  ])("finds the call in %j", (src, expected) => {
    expect(call(src)).toEqual(expected);
  });

  it.each(["if (x‸", "while (a, ‸", "sizeof(‸", "x = 1; ‸", "foo(a); ‸", "int main(void) {\n  ‸"])("is null in %j", (src) => {
    expect(call(src)).toBeNull();
  });

  it("reports the opening parenthesis", () => {
    const { code, line, column } = withCursor("  foo(a, ‸");
    expect(activeCall(lexC(code), { line, column })?.open).toEqual({ line: 1, column: 6 });
  });
});

const SOURCE = doublySource
  .replace("#include <stdlib.h>\n", "#include <stdlib.h>\n#define MAX(a, b) ((a) > (b) ? (a) : (b))\nint abs(int v) { return v; }\nint cmp(const void *, const void *);\n")
  .replace("    return 0;\n}", "    @@\n    return 0;\n}");

function help(probe: string, extra: Partial<SignatureRequest> = {}, source = SOURCE) {
  return signatureHelpAt({ file: "t.c", ...withCursor(source.replace("@@", probe)), readOnly: false, ...extra });
}

const slices = (probe: string) => {
  const result = help(probe);
  return result?.parameters.map(([a, b]) => result.label.slice(a, b));
};

describe("signatureHelpAt", () => {
  it("is suppressed when read-only or outside code", () => {
    expect(help("malloc(‸", { readOnly: true })).toBeNull();
    expect(help("// malloc(‸")).toBeNull();
  });

  it("shows libc signatures", () => {
    expect(help("malloc(‸")).toMatchObject({ label: "void *malloc(size_t size)", activeParameter: 0 });
    expect(help("malloc(‸")?.documentation).not.toBeNull();
    expect(help("memcpy(a, ‸")?.activeParameter).toBe(1);
    expect(slices("memcpy(a, ‸")).toEqual(["void *dest", "const void *src", "size_t n"]);
  });

  it("clamps the active parameter of variadic functions only", () => {
    expect(help('printf("%d %d", a, b, ‸')?.activeParameter).toBe(1);
    expect(help("malloc(a, ‸")?.activeParameter).toBe(1);
  });

  it("shows user functions, also in an unclosed buffer", () => {
    expect(help("push_back(t, ‸")).toMatchObject({ label: "DNode *push_back(DNode *tail, int data)", activeParameter: 1 });
    const unclosed = SOURCE.slice(0, SOURCE.indexOf("@@")) + "@@";
    expect(help("push_back(t, ‸", {}, unclosed)).toMatchObject({ label: "DNode *push_back(DNode *tail, int data)", activeParameter: 1 });
  });

  it("user function shadows libc", () => {
    expect(help("abs(‸")?.label).toBe("int abs(int v)");
  });

  it("shows function-like macros", () => {
    expect(help("MAX(x, ‸")).toMatchObject({ label: "MAX(a, b)", activeParameter: 1 });
    expect(slices("MAX(x, ‸")).toEqual(["a", "b"]);
  });

  it("shows unnamed prototype parameters", () => {
    expect(slices("cmp(‸")).toEqual(["const void *", "const void *"]);
  });

  it("is null for unknown callees", () => {
    expect(help("mystery(‸")).toBeNull();
  });
});
