import { describe, expect, it } from "vitest";
import { lexC } from "../../../lib/cLexer";
import { C_KEYWORDS } from "./cLanguage";
import { formatDeclaration, formatSignature, parseDeclaration, parsePrototype, type ParseContext } from "./declarations";
import type { AggregateDecl, EnumDecl } from "./types";

function collect() {
  const aggregates: AggregateDecl[] = [];
  const enums: EnumDecl[] = [];
  const ctx: ParseContext = { onAggregate: (a) => aggregates.push(a), onEnum: (e) => enums.push(e) };
  return { aggregates, enums, ctx };
}

function decl(src: string) {
  return parseDeclaration(lexC(src), 0, collect().ctx);
}

describe("parseDeclaration", () => {
  it("binds stars per declarator", () => {
    const d = decl("int *a, b, c[10], **d;")!;
    expect(d.declarators.map((x) => [x.name, x.type.text, x.type.pointers, x.type.arrays])).toEqual([
      ["a", "int *", 1, []],
      ["b", "int", 0, []],
      ["c", "int [10]", 0, ["10"]],
      ["d", "int **", 2, []],
    ]);
    expect(d.end).toBe(lexC("int *a, b, c[10], **d;").length);
  });

  it("splits multi-declarators with initializers that contain commas", () => {
    expect(decl("Node *curr = head, *prev = NULL;")!.declarators.map((x) => [x.name, x.type.text])).toEqual([
      ["curr", "Node *"],
      ["prev", "Node *"],
    ]);
    expect(decl("int m = f(a, b), n = {1, 2}[0];")!.declarators.map((x) => x.name)).toEqual(["m", "n"]);
  });

  it("keeps qualifiers in the text and drops storage classes", () => {
    expect(decl("static const char *name;")!.declarators[0]?.type).toEqual({ text: "const char *", base: "char", pointers: 1, arrays: [] });
    expect(decl("unsigned long long big;")!.declarators[0]?.type.base).toBe("unsigned long long");
  });

  it("records each declarator's position", () => {
    expect(decl("int a,\n    *b;")!.declarators.map((x) => x.at)).toEqual([
      { line: 1, column: 5 },
      { line: 2, column: 6 },
    ]);
  });

  it("reports aggregate bodies, flattening anonymous members", () => {
    const { aggregates, ctx } = collect();
    const d = parseDeclaration(lexC("struct Outer { struct Inner { int v; } in; union { int i; float f; }; } o;"), 0, ctx)!;
    expect(aggregates.map((a) => a.key)).toEqual(["struct Inner", "struct Outer"]);
    expect(aggregates[0]).toMatchObject({ kind: "struct", tag: "Inner", line: 1 });
    expect(aggregates[0]?.members.map((m) => m.name)).toEqual(["v"]);
    expect(aggregates[1]?.members.map((m) => [m.name, m.type.text])).toEqual([
      ["in", "struct Inner"],
      ["i", "int"],
      ["f", "float"],
    ]);
    expect(d.declarators.map((x) => [x.name, x.type.base])).toEqual([["o", "struct Outer"]]);
  });

  it("reports anonymous aggregates that carry a member name", () => {
    const { aggregates, ctx } = collect();
    parseDeclaration(lexC("struct S { union { int i; } u; };"), 0, ctx);
    expect(aggregates.map((a) => a.key)).toEqual(["union @1:18", "struct S"]);
    expect(aggregates[1]?.members[0]?.type).toMatchObject({ base: "union @1:18", text: "union {…}" });
  });

  it("keys anonymous aggregates by position", () => {
    const { aggregates, ctx } = collect();
    const d = parseDeclaration(lexC("typedef struct { int x, y; } Point;"), 0, ctx)!;
    expect(d.isTypedef).toBe(true);
    expect(d.declarators[0]).toMatchObject({ name: "Point", type: { base: "struct @1:16", text: "struct {…}" } });
    expect(aggregates[0]).toMatchObject({ tag: null, key: "struct @1:16" });
    expect(aggregates[0]?.members.map((m) => m.name)).toEqual(["x", "y"]);
  });

  it("reads typedef aliases of tags and pointers", () => {
    expect(decl("typedef struct Node *NodePtr;")!.declarators[0]).toMatchObject({
      name: "NodePtr",
      type: { text: "struct Node *", base: "struct Node", pointers: 1 },
    });
    expect(decl("typedef unsigned long u64;")!.declarators[0]?.type.text).toBe("unsigned long");
  });

  it("records enum constants with raw values", () => {
    const { enums, ctx } = collect();
    const d = parseDeclaration(lexC("enum Color { RED, GREEN = 5, BLUE = 1 << 3 };"), 0, ctx)!;
    expect(d.declarators).toEqual([]);
    expect(enums).toEqual([
      {
        tag: "Color",
        line: 1,
        constants: [
          { name: "RED", value: null, line: 1 },
          { name: "GREEN", value: "5", line: 1 },
          { name: "BLUE", value: "1 << 3", line: 1 },
        ],
      },
    ]);
  });

  it("parses functions, prototypes, unnamed and variadic parameters", () => {
    const tokens = lexC("static DNode *push_back(DNode *tail, int data) {");
    const f = parseDeclaration(tokens, 0, collect().ctx)!;
    expect(f.opensBody).toBe(true);
    expect(tokens[f.end]?.text).toBe("{");
    expect(f.declarators[0]).toMatchObject({ name: "push_back", type: { text: "DNode *" } });
    expect(f.declarators[0]?.function?.params.map((p) => formatDeclaration(p.type, p.name))).toEqual(["DNode *tail", "int data"]);
    expect(decl("int main(void);")!.declarators[0]?.function?.params).toEqual([]);
    expect(decl("int cmp(const void *, size_t);")!.declarators[0]?.function?.params.map((p) => p.name)).toEqual([null, null]);
    expect(decl("int logf(const char *fmt, ...);")!.declarators[0]?.function?.variadic).toBe(true);
  });

  it("parses a definition whose return type is a typedef name", () => {
    expect(decl("Node *make(int v) {")).toMatchObject({ opensBody: true, declarators: [{ name: "make" }] });
  });

  it("reads a parenthesized plain pointer as a pointer, not a function pointer", () => {
    const type = decl("int (*p) = &x;")!.declarators[0]!.type;
    expect(type).toEqual({ text: "int *", base: "int", pointers: 1, arrays: [] });
    expect(formatDeclaration(type, "p")).toBe("int *p");
    expect(decl("int (*legacy)();")!.declarators[0]!.type.text).toBe("int (*)()");
  });

  it("reads function pointers", () => {
    const type = decl("int (*cmp)(const void *, const void *);")!.declarators[0]!.type;
    expect(type).toEqual({ text: "int (*)(const void *, const void *)", base: "int (*)(const void *, const void *)", pointers: 1, arrays: [] });
    expect(formatDeclaration(type, "cmp")).toBe("int (*cmp)(const void *, const void *)");
    const ops = decl("int (*ops[2])(int);")!.declarators[0]!;
    expect(ops).toMatchObject({ name: "ops", function: null, type: { text: "int (*[2])(int)", base: "int (*)(int)", pointers: 1, arrays: ["2"] } });
    expect(formatDeclaration(ops.type, "ops")).toBe("int (*ops[2])(int)");
    expect(formatDeclaration(decl("char *(*name)(int);")!.declarators[0]!.type, "name")).toBe("char *(*name)(int)");
  });

  it("reads pointers to arrays, not function pointers", () => {
    const src = "int (*p)[4], (*mat)[3][4], n;";
    const d = decl(src)!;
    expect(d.declarators.map((x) => [x.name, x.type, x.function])).toEqual([
      ["p", { text: "int (*)[4]", base: "int", pointers: 1, arrays: ["4"] }, null],
      ["mat", { text: "int (*)[3][4]", base: "int", pointers: 1, arrays: ["3", "4"] }, null],
      ["n", { text: "int", base: "int", pointers: 0, arrays: [] }, null],
    ]);
    expect(d.end).toBe(lexC(src).length);
    expect(formatDeclaration(d.declarators[0]!.type, "p")).toBe("int (*p)[4]");
    expect(formatDeclaration(d.declarators[1]!.type, "mat")).toBe("int (*mat)[3][4]");
  });

  it("counts the element's stars in a pointer to an array", () => {
    const type = decl("struct Node *(*rows)[8];")!.declarators[0]!.type;
    expect(type).toEqual({ text: "struct Node *(*)[8]", base: "struct Node", pointers: 2, arrays: ["8"] });
    expect(formatDeclaration(type, "rows")).toBe("struct Node *(*rows)[8]");
  });

  it("reads pointer-to-array parameters", () => {
    const f = parsePrototype("void f(int (*p)[4], size_t n)")!;
    expect(f.params).toEqual([
      { name: "p", type: { text: "int (*)[4]", base: "int", pointers: 1, arrays: ["4"] } },
      { name: "n", type: { text: "size_t", base: "size_t", pointers: 0, arrays: [] } },
    ]);
    expect(formatSignature(f).label).toBe("void f(int (*p)[4], size_t n)");
  });

  it("keeps an explicit (void) parameter list in function pointer types", () => {
    expect(decl("void (*cb)(void);")!.declarators[0]!.type.text).toBe("void (*)(void)");
    expect(decl("int (*legacy)();")!.declarators[0]!.type.text).toBe("int (*)()");
    expect(formatSignature(parsePrototype("int atexit(void (*func)(void))")!).label).toBe("int atexit(void (*func)(void))");
  });

  it("rejects statements that are not declarations", () => {
    for (const s of ["return x;", "x = 1;", "curr->next = n;", 'printf("%d", x);', "x++;", "sizeof(int);", "goto end;"]) {
      expect(decl(s)).toBeNull();
    }
  });

  it("survives broken input", () => {
    expect(decl("Node *n = malloc(\nint z;")!.declarators.map((x) => x.name)).toEqual(["n"]);
    const { aggregates, ctx } = collect();
    expect(parseDeclaration(lexC("struct P { int x; int y"), 0, ctx)).not.toBeNull();
    expect(aggregates[0]?.members.map((m) => m.name)).toEqual(["x", "y"]);
    expect(() => decl("struct { ( ( ( [ ] } } ;")).not.toThrow();
    expect(() => decl("int")).not.toThrow();
  });

  it("stops at an unmatched closing brace without consuming it", () => {
    const tokens = lexC("int a = 1 }");
    const d = parseDeclaration(tokens, 0, collect().ctx)!;
    expect(d.declarators.map((x) => x.name)).toEqual(["a"]);
    expect(tokens[d.end]?.text).toBe("}");
  });

  it("skips aggregate bodies nested past the depth cap", () => {
    const deep = "struct A { ".repeat(200) + "int v; " + "} m; ".repeat(200);
    const { aggregates, ctx } = collect();
    expect(() => parseDeclaration(lexC(deep), 0, ctx)).not.toThrow();
    expect(aggregates.length).toBeLessThan(200);
  });
});

describe("formatting", () => {
  it("places the name after the stars and before array dimensions", () => {
    expect(formatDeclaration({ text: "int *", base: "int", pointers: 1, arrays: [] }, "a")).toBe("int *a");
    expect(formatDeclaration({ text: "int [10]", base: "int", pointers: 0, arrays: ["10"] }, "a")).toBe("int a[10]");
    expect(formatDeclaration({ text: "int [10]", base: "int", pointers: 0, arrays: ["10"] }, null)).toBe("int [10]");
  });

  it("formats signatures with parameter offsets", () => {
    const s = formatSignature(parsePrototype("void *memcpy(void *dest, const void *src, size_t n)")!);
    expect(s.label).toBe("void *memcpy(void *dest, const void *src, size_t n)");
    expect(s.parameters.map(([a, b]) => s.label.slice(a, b))).toEqual(["void *dest", "const void *src", "size_t n"]);
    const printf = formatSignature(parsePrototype("int printf(const char *format, ...)")!);
    expect(printf.label).toBe("int printf(const char *format, ...)");
    expect(printf.parameters.map(([a, b]) => printf.label.slice(a, b))).toEqual(["const char *format", "..."]);
  });

  it("returns null for text that is not a prototype", () => {
    expect(parsePrototype("x = 1")).toBeNull();
    expect(parsePrototype("int value")).toBeNull();
  });
});

describe("C_KEYWORDS", () => {
  it("lists the C99 and C11 keywords", () => {
    expect(C_KEYWORDS).toHaveLength(44);
    expect(new Set(C_KEYWORDS).size).toBe(44);
    expect(C_KEYWORDS).toEqual(expect.arrayContaining(["restrict", "_Bool", "_Static_assert", "_Thread_local", "inline"]));
  });
});
