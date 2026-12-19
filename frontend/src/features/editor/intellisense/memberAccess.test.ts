import { describe, expect, it } from "vitest";
import { withCursor } from "../../../test/cursor";
import { memberContextAt } from "./memberAccess";
import { resolveTypedefs, visibleVariables } from "./scope";
import { indexSource } from "./symbolIndex";

const FIXTURE = [
  "typedef struct Node { int key; struct Node *left, *right; } Node;",
  "typedef Node *NodePtr;",
  "struct Edge { int to; struct Edge *next; };",
  "struct Graph { int V; struct Edge **adj; };",
  "typedef struct { int x, y; } Point;",
  "Node *find(Node *r, int k);",
  "int main(void) {",
  "    Node root, *curr = &root, nodes[4], *arr[4];",
  "    NodePtr p = curr, *pp = &p;",
  "    struct Graph g;",
  "    Point pt;",
  "    int n = 0, i = 0, u = 0;",
  "    ‸",
  "}",
].join("\n");

function contextAt(src: string) {
  const { code, line, column } = withCursor(src);
  return memberContextAt(indexSource("t.c", code), { line, column });
}

const probe = (text: string) => contextAt(FIXTURE.replace("‸", `${text}‸`));
const names = (text: string) => probe(text)?.members.map((m) => m.name);

describe("memberContextAt", () => {
  it.each(["curr->", "root.", "curr->left->", "nodes[i].", "arr[i]->", "(*p).", "(*pp)->", "p->", "find(curr, 3)->", "(&root)->"])(
    "resolves %s",
    (text) => {
      expect(names(text)).toEqual(["key", "left", "right"]);
    },
  );

  it.each(["root->", "curr.", "curr->left.", "nodes[i]->", "pp->", "n.", "unknown->", "((Node *)p)->"])("gives no members for %s", (text) => {
    expect(names(text)).toEqual([]);
  });

  it.each(["g.adj[u]->", "g.adj[u]->next->"])("follows pointer tables in %s", (text) => {
    expect(names(text)).toEqual(["to", "next"]);
  });

  it("resolves anonymous typedef'd aggregates", () => {
    expect(names("pt.")).toEqual(["x", "y"]);
  });

  it.each(["n > ", "1.", "x = 3"])("is null without a member access: %s", (text) => {
    expect(probe(text)).toBeNull();
  });

  it("reports member types and the operator", () => {
    const context = probe("curr->");
    expect(context?.op).toBe("->");
    expect(context?.members.map((m) => m.type.text)).toEqual(["int", "struct Node *", "struct Node *"]);
    expect(probe("root.")?.op).toBe(".");
  });

  it("reports the column where a typed prefix starts", () => {
    const typed = probe("curr->le");
    const caretLine = FIXTURE.split("\n")[12] ?? "";
    expect(typed?.prefixColumn).toBe(caretLine.indexOf("‸") + "curr->".length + 1);
    expect(typed?.members.map((m) => m.name)).toEqual(["key", "left", "right"]);
    expect(probe("curr->")?.prefixColumn).toBe(caretLine.indexOf("‸") + "curr->".length + 1);
  });

  it("shadowing", () => {
    const shadowed = FIXTURE.replace("‸", "{ int curr; curr->‸ }");
    expect(contextAt(shadowed)?.members).toEqual([]);
    const after = FIXTURE.replace("‸", "{ int curr; }\n    curr->‸");
    expect(contextAt(after)?.members.map((m) => m.name)).toEqual(["key", "left", "right"]);
  });

  it("forward declarations", () => {
    const src = ["typedef struct Node Node;", "int f(void) {", "    Node *x;", "    x->‸", "}", "struct Node { int key; struct Node *next; };"].join("\n");
    expect(contextAt(src)?.members.map((m) => m.name)).toEqual(["key", "next"]);
  });

  it("calls of libc functions resolve", () => {
    const src = ["struct tm { int tm_sec; int tm_min; };", "int main(void) {", "    time_t t;", "    localtime(&t)->‸", "}"].join("\n");
    expect(contextAt(src)?.members.map((m) => m.name)).toEqual(["tm_sec", "tm_min"]);
  });

  it("survives pathological receivers", () => {
    expect(() => probe(`${"(".repeat(500)}curr${")".repeat(500)}->`)).not.toThrow();
    expect(() => probe(`curr${")".repeat(50)}->`)).not.toThrow();
    expect(names(`${"(".repeat(500)}curr${")".repeat(500)}->`)).toEqual([]);
  });
});

describe("visibleVariables", () => {
  const visible = (src: string) => {
    const { code, line, column } = withCursor(src);
    return visibleVariables(indexSource("t.c", code), { line, column }).map((v) => v.name);
  };

  it("lists innermost first", () => {
    expect(visible("int g;\nint f(int a) {\n  int b;\n  {\n    int c;\n    ‸\n  }\n}")).toEqual(["c", "b", "a", "g"]);
  });

  it("omits variables declared after the caret", () => {
    expect(visible("int f(void) {\n  int a;\n  ‸\n  int b;\n}")).toEqual(["a"]);
  });

  it("omits a for variable after its loop", () => {
    expect(visible("int f(void) {\n  for (int i = 0; i < 3; i++) {\n    ‸\n  }\n}")).toEqual(["i"]);
    expect(visible("int f(void) {\n  for (int i = 0; i < 3; i++) {\n  }\n  ‸\n}")).toEqual([]);
  });

  it("shows a parameter only inside its body", () => {
    expect(visible("int f(int a) {\n  ‸\n}")).toEqual(["a"]);
    expect(visible("int f(int a) {\n}\nint g(void) {\n  ‸\n}")).toEqual([]);
    expect(visible("int f(int a) {\n}\n‸")).toEqual([]);
  });

  it("removes shadowed names", () => {
    expect(visible("int x;\nint f(void) {\n  int x;\n  ‸\n}")).toEqual(["x"]);
  });
});

describe("resolveTypedefs", () => {
  it("terminates on typedef cycles", () => {
    const index = indexSource("t.c", "typedef A B;\ntypedef B A;\nB v;");
    const v = index.variables.find((x) => x.name === "v");
    expect(v).toBeDefined();
    expect(() => resolveTypedefs(v!.type, index)).not.toThrow();
  });

  it("puts outer array dimensions first", () => {
    const index = indexSource("t.c", "typedef int Row[4];\nRow m[3];");
    const m = index.variables.find((x) => x.name === "m");
    expect(resolveTypedefs(m!.type, index)).toMatchObject({ base: "int", pointers: 0, arrays: ["3", "4"] });
  });

  it("appends the alias's pointers", () => {
    const index = indexSource("t.c", "typedef struct Node Node;\ntypedef Node *NodePtr;\nNodePtr *pp;");
    const pp = index.variables.find((x) => x.name === "pp");
    expect(resolveTypedefs(pp!.type, index)).toMatchObject({ base: "struct Node", pointers: 2, arrays: [] });
  });
});

describe("memberContextAt after a control-statement condition (TL-040)", () => {
  it.each(["if (n) (*p).", "while (n) (*p).", "for (;;) (*p).", "switch (n) (*p)."])("resolves %s", (text) => {
    expect(names(text)).toEqual(["key", "left", "right"]);
  });
});
