import { describe, expect, it } from "vitest";
import { lexC } from "../../../lib/cLexer";
import doublySource from "../../../presets/c/doubly_list.c?raw";
import { withCursor } from "../../../test/cursor";
import { markdownText } from "../markdown";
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

  it("documents macros as a C code block, so * and _ are not read as emphasis", () => {
    const withMacro = (definition: string) => SOURCE.replace("#include <stdlib.h>\n", `#include <stdlib.h>\n${definition}\n`);
    expect(help("CUBE(‸", {}, withMacro("#define CUBE(x) ((x)*(x)*(x))"))?.documentation).toBe("```c\n#define CUBE(x) ((x)*(x)*(x))\n```");
    expect(help("ID(‸", {}, withMacro("#define ID(a_b) (a_b * __LINE__)"))?.documentation).toBe("```c\n#define ID(a_b) (a_b * __LINE__)\n```");
    expect(help("Q(‸", {}, withMacro('#define Q(x) "```" #x'))?.documentation).toBe('````c\n#define Q(x) "```" #x\n````');
  });

  it("escapes libc documentation prose", () => {
    expect(help("rand(‸")?.documentation).toBe(markdownText("Returns a pseudo-random int in [0, RAND_MAX]."));
  });

  it("shows unnamed prototype parameters", () => {
    expect(slices("cmp(‸")).toEqual(["const void *", "const void *"]);
  });

  it("is null for unknown callees", () => {
    expect(help("mystery(‸")).toBeNull();
  });

  it("stays open inside string and char arguments", () => {
    expect(help('printf("a, b ‸")')).toMatchObject({ label: "int printf(const char *format, ...)", activeParameter: 0 });
    expect(help('printf("%d", x, "‸")')?.activeParameter).toBe(1);
    expect(help("putchar('‸')")).toMatchObject({ label: "int putchar(int c)", activeParameter: 0 });
  });

  it("ignores the parameter list of a function being declared", () => {
    const fileScope = (probe: string) => help(probe, {}, SOURCE.replace("int main(void)", "@@\nint main(void)").replace("    @@\n", ""));
    expect(fileScope("void insert(int key, ‸")).toBeNull();
    expect(fileScope("void insert(‸")).toBeNull();
    expect(fileScope("int abs(‸")).toBeNull();
    expect(fileScope("int cmp(const void *a, ‸")).toBeNull();
    expect(fileScope("int grid[MAX(4, ‸")).toMatchObject({ label: "MAX(a, b)", activeParameter: 1 });
    expect(signatureHelpAt({ file: "t.c", ...withCursor("void insert(int key, ‸"), readOnly: false })).toBeNull();
  });

  it("prefers a definition over an earlier prototype", () => {
    const defined = `${SOURCE}\nint cmp(const void *left, const void *right) { return 0; }\n`;
    expect(slices("cmp(‸")).toEqual(["const void *", "const void *"]);
    expect(help("cmp(a, ‸", {}, defined)).toMatchObject({ label: "int cmp(const void *left, const void *right)", activeParameter: 1 });
  });
});

describe("activeCall member calls (TL-040)", () => {
  it.each(["ops->free(p‸", "s.printf(‸", "a.b->free(x, ‸"])("ignores the member call in %j", (src) => {
    expect(call(src)).toBeNull();
  });

  it("still finds the outer call around a member call", () => {
    expect(call("foo(ops->get(x), ‸")).toEqual(["foo", 1]);
  });

  it("offers no libc signature for a same-named member call", () => {
    expect(help("ops->free(‸")).toBeNull();
    expect(help("free(‸")).toMatchObject({ label: "void free(void *ptr)" });
  });
});
