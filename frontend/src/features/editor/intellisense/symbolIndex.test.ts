import { describe, expect, it } from "vitest";
import avlSource from "../../../presets/c/avl_rotations.c?raw";
import doublySource from "../../../presets/c/doubly_list.c?raw";
import { PRESETS } from "../../../presets";
import { formatDeclaration } from "./declarations";
import { indexFor, indexSource } from "./symbolIndex";

const idx = (code: string) => indexSource("main.c", code);
const doubly = idx(doublySource);

function median(samples: number[]): number {
  const sorted = [...samples].sort((a, b) => a - b);
  return sorted[Math.floor(sorted.length / 2)] ?? Infinity;
}

describe("indexSource", () => {
  it("aggregates, unions, enums and multi-declarator fields", () => {
    const index = idx("struct Node { int key; struct Node *next; };\nstruct F { int a, *b, c[10]; };\nenum Color { RED, GREEN = 5, BLUE };");
    expect(index.file).toBe("main.c");
    const node = index.aggregates.find((a) => a.key === "struct Node");
    expect(node?.members.map((m) => [m.name, m.type.text])).toEqual([
      ["key", "int"],
      ["next", "struct Node *"],
    ]);
    expect(index.aggregates.find((a) => a.key === "struct F")?.members.map((m) => m.type.text)).toEqual(["int", "int *", "int [10]"]);
    expect(index.enums[0]?.constants.map((c) => c.name)).toEqual(["RED", "GREEN", "BLUE"]);
  });

  it("every typedef form", () => {
    const index = idx(
      [
        "typedef struct DNode { int data; } DNode;",
        "typedef struct { int x, y; } Point;",
        "typedef union { int i; float f; } Num;",
        "typedef enum { LOW, HIGH } Level;",
        "typedef struct Node Node;",
        "typedef unsigned long u64;",
        "typedef struct Node *NodePtr;",
        "typedef struct Pair Pair, *PairRef;",
      ].join("\n"),
    );
    const td = (name: string) => index.typedefs.find((t) => t.name === name);
    expect(td("DNode")?.type.base).toBe("struct DNode");
    const point = td("Point")?.type.base;
    expect(index.aggregates.find((a) => a.key === point)?.members.map((m) => m.name)).toEqual(["x", "y"]);
    const num = td("Num")?.type.base;
    expect(index.aggregates.find((a) => a.key === num)).toMatchObject({ kind: "union", tag: null });
    expect(td("Level")).toBeDefined();
    expect(index.enums.flatMap((e) => e.constants.map((c) => c.name))).toEqual(["LOW", "HIGH"]);
    expect(td("Node")?.type).toMatchObject({ base: "struct Node", pointers: 0 });
    expect(td("u64")?.type.base).toBe("unsigned long");
    expect(td("NodePtr")?.type).toMatchObject({ base: "struct Node", pointers: 1 });
    expect(td("Pair")?.type).toMatchObject({ base: "struct Pair", pointers: 0 });
    expect(td("PairRef")?.type).toMatchObject({ base: "struct Pair", pointers: 1 });
    expect(index.variables).toEqual([]);
  });

  it("functions with body spans", () => {
    const pushBack = doubly.functions.find((f) => f.name === "push_back");
    expect(pushBack?.returnType.text).toBe("DNode *");
    expect(pushBack?.params.map((p) => formatDeclaration(p.type, p.name))).toEqual(["DNode *tail", "int data"]);
    expect([pushBack?.body?.start.line, pushBack?.body?.end?.line]).toEqual([11, 19]);
    const main = doubly.functions.find((f) => f.name === "main");
    expect(main?.params).toEqual([]);
    expect([main?.body?.start.line, main?.body?.end?.line]).toEqual([21, 32]);
    expect(idx("int helper(int v);").functions[0]).toMatchObject({ name: "helper", body: null });
  });

  it("variables and scopes", () => {
    const local = (name: string, owner: string) => doubly.variables.find((v) => v.name === name && v.owner === owner && v.kind === "local");
    const n = local("n", "push_back");
    expect(n?.type.text).toBe("DNode *");
    expect(n?.scope.end?.line).toBe(19);
    expect(local("head", "main")).toBeDefined();
    expect(local("tail", "main")).toBeDefined();
    const cur = local("cur", "main");
    expect(cur?.scope.start.line).toBe(28);
    expect(cur?.scope.end?.line).toBe(29);
    const param = doubly.variables.find((v) => v.name === "tail" && v.kind === "parameter");
    expect(param).toMatchObject({ owner: "push_back", scope: { start: { line: 11 }, end: { line: 19 } } });
    expect(param).not.toBe(local("tail", "main"));

    const inline = idx("int g = 0, *gp;\nint f(void) {\n  int *a, b;\n  if (g) {\n    int inner = 2;\n  }\n}");
    expect(inline.variables.filter((v) => v.kind === "global").map((v) => [v.name, v.type.text])).toEqual([
      ["g", "int"],
      ["gp", "int *"],
    ]);
    expect(inline.variables.filter((v) => v.kind === "local").map((v) => [v.name, v.type.text, v.scope.start.line, v.scope.end?.line])).toEqual([
      ["a", "int *", 2, 7],
      ["b", "int", 2, 7],
      ["inner", "int", 4, 6],
    ]);
    expect(inline.variables[0]).toMatchObject({ owner: null, scope: { start: { line: 1, column: 1 }, end: null } });
  });

  it("mid-typing tolerance", () => {
    const typing = idx("int main(void) {\n  Node *curr = head;\n  curr->");
    expect(typing.variables.find((v) => v.name === "curr")).toMatchObject({ kind: "local", owner: "main", scope: { end: null } });
    expect(typing.functions[0]?.body?.end).toBeNull();
    expect(idx("int a = 1\nint b = 2;\nint c;").variables.map((v) => v.name)).toEqual(["a", "c"]);
    expect(idx("}\n)\nint after;").variables.map((v) => v.name)).toEqual(["after"]);
  });

  it("never throws on any prefix", { timeout: 30_000 }, () => {
    for (const preset of PRESETS) {
      const full = idx(preset.code);
      for (let k = 0; k <= preset.code.length; k += 13) expect(() => idx(preset.code.slice(0, k))).not.toThrow();
      const lines = preset.code.split("\n");
      let offset = 0;
      lines.forEach((text, i) => {
        offset += text.length;
        const prefix = idx(preset.code.slice(0, offset));
        const expected = full.functions.filter((f) => f.line <= i + 1).map((f) => f.name);
        expect(prefix.functions.map((f) => f.name), `${preset.id} cut after line ${i + 1}`).toEqual(expected);
        offset += 1;
      });
    }
  });

  it("pathological input", () => {
    expect(() => idx("int x = " + "(".repeat(2000) + ";")).not.toThrow();
    expect(() => idx("struct S{".repeat(200))).not.toThrow();
    expect(() => idx("#define")).not.toThrow();
    expect(() => idx("#include <")).not.toThrow();
    const big = Array.from({ length: Math.ceil(5000 / doublySource.split("\n").length) }, () => doublySource).join("\n");
    const started = performance.now();
    const index = idx(big);
    expect(performance.now() - started).toBeLessThan(250);
    expect(index.functions.length).toBeGreaterThan(100);
  });
});

describe("indexFor", () => {
  it("memoizes per file", () => {
    const first = indexFor("a.c", "int x;");
    expect(indexFor("a.c", "int x;")).toBe(first);
    const changed = indexFor("a.c", "int y;");
    expect(changed).not.toBe(first);
    indexFor("b.c", "int z;");
    expect(indexFor("a.c", "int y;")).toBe(changed);
    expect(changed.file).toBe("a.c");
  });

  it("keystroke budget", () => {
    indexSource("avl.c", avlSource);
    const samples: number[] = [];
    for (let k = 0; k < 15; k += 1) {
      const started = performance.now();
      indexSource("avl.c", avlSource);
      samples.push(performance.now() - started);
    }
    expect(median(samples)).toBeLessThan(5);
  });
});

describe("indexSource C grammar edge cases (TL-040)", () => {
  const variable = (index: ReturnType<typeof idx>, name: string) => index.variables.find((v) => v.name === name);

  it("ends a braceless for scope at the closing brace of its nested body", () => {
    const index = idx(
      [
        "int main(void) {", // 1
        "  for (int i = 0; i < 2; i++)", // 2
        "    for (int j = 0; j < 2; j++) {", // 3
        "      i += j;", // 4
        "    }", // 5
        "  int after = 0;", // 6
        "}", // 7
      ].join("\n"),
    );
    expect(variable(index, "i")?.scope).toEqual({ start: { line: 2, column: 7 }, end: { line: 5, column: 5 } });
    expect(variable(index, "j")?.scope.end).toEqual({ line: 5, column: 5 });
  });

  it("follows else and do-while past a braced body of a braceless for", () => {
    const index = idx(
      [
        "int main(void) {", // 1
        "  for (int i = 0; i < 2; i++)", // 2
        "    if (i) { i++; } else { i--; }", // 3
        "  for (int k = 0; k < 2; k++)", // 4
        "    do { k++; } while (k < 1);", // 5
        "  return 0;", // 6
        "}", // 7
      ].join("\n"),
    );
    expect(variable(index, "i")?.scope.end).toEqual({ line: 3, column: 33 });
    expect(variable(index, "k")?.scope.end).toEqual({ line: 5, column: 30 });
  });

  it("does not let an outer if's else continue a braceless for body", () => {
    const index = idx(
      [
        "int main(void) {", // 1
        "  int n = 0;", // 2
        "  if (n)", // 3
        "    for (int i = 0; i < 2; i++)", // 4
        "      for (int j = 0; j < 2; j++) { n += j; }", // 5
        "  else { n--; }", // 6
        "  if (n)", // 7
        "    for (int k = 0; k < 2; k++)", // 8
        "      if (k) { n++; } else { n--; }", // 9
        "  else { n = 1; }", // 10
        "  return 0;", // 11
        "}", // 12
      ].join("\n"),
    );
    expect(variable(index, "i")?.scope.end).toEqual({ line: 5, column: 45 });
    expect(variable(index, "j")?.scope.end).toEqual({ line: 5, column: 45 });
    expect(variable(index, "k")?.scope.end).toEqual({ line: 9, column: 35 });
  });

  it("keeps a braceless for scope past a compound literal in its body", () => {
    const index = idx("typedef struct { int v; } Node;\nint main(void) {\n  Node x;\n  for (int i = 0; i < 2; i++)\n    x = (Node){ i };\n  return 0;\n}");
    expect(variable(index, "i")?.scope.end).toEqual({ line: 5, column: 20 });
  });

  it("places a parameter at its declarator, not at a same-named struct tag", () => {
    const index = idx("struct item { int v; };\nvoid f(struct item *item, int v) {\n  item->v = v;\n}");
    const item = index.variables.find((v) => v.name === "item" && v.kind === "parameter");
    expect(item?.at).toEqual({ line: 2, column: 21 });
    expect(index.variables.find((v) => v.name === "v" && v.kind === "parameter")?.at).toEqual({ line: 2, column: 31 });
  });

  it("indexes pointer-to-array and function-pointer declarators of a typedef type", () => {
    const index = idx("typedef struct N { int v; } Node;\nNode (*rows)[4];\nint main(void) {\n  Node (*fn)(int);\n  Node (**pp)[2] = 0;\n  free(*pp);\n  return 0;\n}");
    expect(index.variables.map((v) => [v.name, v.kind, v.type.text])).toEqual([
      ["rows", "global", "Node (*)[4]"],
      ["fn", "local", "Node (*)(int)"],
      ["pp", "local", "Node (**)[2]"],
    ]);
  });
});
