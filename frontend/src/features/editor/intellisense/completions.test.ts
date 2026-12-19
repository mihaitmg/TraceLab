import { describe, expect, it } from "vitest";
import doublySource from "../../../presets/c/doubly_list.c?raw";
import { withCursor } from "../../../test/cursor";
import { C_DIRECTIVES } from "./cSnippets";
import { completionsAt, type CandidateKind, type CompletionRequest } from "./completions";
import { LIBC_HEADERS } from "./libcCatalog";

const FIXTURE = [
  "#include <stdio.h>",
  "#include <stdlib.h>",
  "#define CAP 8",
  "#define MAX(a, b) ((a) > (b) ? (a) : (b))",
  "typedef struct DNode { int data; struct DNode *prev, *next; } DNode;",
  "enum Color { RED, GREEN };",
  "int counter = 0;",
  "static int twice(int x) { return x * 2; }",
  "int main(void) {",
  "    DNode *head = NULL;",
  "    int total = 0;",
  "    @@",
  "}",
].join("\n");

const at = (text: string) => FIXTURE.replace("@@", text);

function run(src: string, extra: Partial<CompletionRequest> = {}) {
  return completionsAt({ file: "t.c", ...withCursor(src), readOnly: false, triggerCharacter: null, ...extra });
}

const labels = (src: string, extra: Partial<CompletionRequest> = {}) => run(src, extra)?.candidates.map((c) => c.label);

describe("completionsAt", () => {
  it("suppressed when read-only or outside code", () => {
    expect(run(at("‸"), { readOnly: true })).toBeNull();
    for (const text of ["// c‸", '"st‸r"', "'a‸'", "/* ‸ */"]) {
      expect(run(at(text)), text).toBeNull();
      expect(run(at(text), { triggerCharacter: "." }), text).toBeNull();
    }
  });

  it("directives at line start", () => {
    const result = run("#inc‸");
    expect(result?.candidates.map((c) => c.label)).toEqual(C_DIRECTIVES.map((d) => `#${d}`));
    expect(result?.candidates[0]).toMatchObject({
      label: "#include",
      kind: "directive",
      snippet: true,
      retrigger: true,
      insertText: "include <$0>",
      filterText: "include",
    });
    expect(result?.candidates[1]).toMatchObject({ label: "#define", insertText: "define", snippet: false, filterText: "define" });
    expect(result?.replaceFrom).toBe(2);
  });

  it("standard headers inside #include <", () => {
    const open = run("#include <st‸");
    expect(open?.candidates.map((c) => c.label)).toEqual([...LIBC_HEADERS]);
    expect(open?.candidates.find((c) => c.label === "stdio.h")).toMatchObject({ kind: "header", insertText: "stdio.h>" });
    expect(open?.replaceFrom).toBe("#include <".length + 1);
    expect(run("#include <st‸dio.h>")?.candidates.find((c) => c.label === "stdio.h")?.insertText).toBe("stdio.h");
  });

  it("trigger characters outside their context", () => {
    expect(run(at("x = a #‸"), { triggerCharacter: "#" })).toBeNull();
    expect(run(at("if (a <‸"), { triggerCharacter: "<" })).toBeNull();
    expect(run(at("if (a >‸"), { triggerCharacter: ">" })).toBeNull();
    expect(run(at("12.‸"), { triggerCharacter: "." })).toBeNull();
    expect(run(at("12‸"))).toBeNull();
  });

  it("member access", () => {
    const result = run(at("head->‸"), { triggerCharacter: ">" });
    expect(result?.candidates.map((c) => c.label)).toEqual(["data", "prev", "next"]);
    expect(result?.candidates.map((c) => c.kind)).toEqual(["field", "field", "field"]);
    expect(result?.candidates.map((c) => c.detail)).toEqual(["int", "struct DNode *", "struct DNode *"]);
    const sorts = result?.candidates.map((c) => c.sortText) ?? [];
    expect([...sorts].sort()).toEqual(sorts);
    expect(run(at("head.‸"), { triggerCharacter: "." })).toEqual({ candidates: [], replaceFrom: 10 });
  });

  it("details a function by its definition, not an earlier prototype", () => {
    const src = at("cm‸").replace("int main(void) {", "int cmp(const void *, const void *);\nint main(void) {") + "\nint cmp(const void *left, const void *right) { return 0; }\n";
    const found = run(src)?.candidates.filter((c) => c.label === "cmp");
    expect(found?.map((c) => [c.kind, c.detail])).toEqual([["function", "int cmp(const void *left, const void *right)"]]);
  });

  describe("identifier list", () => {
    const result = run(at("‸"));
    const find = (label: string, kind?: CandidateKind) => result?.candidates.find((c) => c.label === label && (kind === undefined || c.kind === kind));
    const tier = (label: string, kind?: CandidateKind) => find(label, kind)?.sortText[0];

    it("ranks by tier", () => {
      expect([tier("head"), tier("total")]).toEqual(["1", "1"]);
      for (const [label, kind] of [
        ["counter"], ["twice"], ["main", "function"], ["DNode", "typedef"], ["Color"], ["RED"], ["CAP"], ["MAX"],
      ] as [string, CandidateKind?][]) {
        expect(tier(label, kind), label).toBe("2");
      }
      for (const label of ["printf", "malloc", "NULL"]) expect(tier(label), label).toBe("3");
      expect(tier("for", "keyword")).toBe("4");
      expect(tier("for", "snippet")).toBe("4");
      expect((find("for", "snippet")?.sortText ?? "") < (find("for", "keyword")?.sortText ?? "")).toBe(true);
      expect(tier("memcpy")).toBe("5");
      expect(find("memcpy")?.detail.startsWith("<string.h> ")).toBe(true);
      expect(find("memcpy")?.documentation).toMatch(/\n\nRequires \\#include \\<string\\\.h\\>\\\.$/);
      expect(find("malloc")?.documentation).not.toMatch(/Requires/);
    });

    it("uses the sortText format tier-rank", () => {
      for (const c of result?.candidates ?? []) expect(c.sortText, c.label).toMatch(/^[1-5]-\d{4}$/);
    });

    it("details", () => {
      expect(find("head")?.detail).toBe("DNode *");
      expect(find("twice")?.detail).toBe("int twice(int x)");
      expect(find("MAX")?.detail).toBe("#define MAX(a, b)");
      expect(find("CAP")?.detail).toBe("#define CAP 8");
      expect(find("malloc")?.detail).toBe("<stdlib.h> void *malloc(size_t size)");
      expect(find("RED")?.detail).toBe("enum Color");
      expect(find("DNode", "typedef")?.detail).toBe("typedef struct DNode DNode");
      expect(find("NULL")?.detail).toBe("<stdio.h> constant");
      expect(find("size_t")?.detail).toBe("<stdio.h> type");
      expect(find("for", "keyword")?.detail).toBe("keyword");
      expect(find("for", "snippet")).toMatchObject({ detail: "for loop", snippet: true });
    });

    it("lists each libc name once", () => {
      const names = (result?.candidates ?? []).filter((c) => c.kind.startsWith("libc")).map((c) => c.label);
      expect(new Set(names).size).toBe(names.length);
    });
  });

  it("scope", () => {
    const inTwice = run(FIXTURE.replace("{ return x * 2; }", "{ return x * 2; ‸ }").replace("@@", ""));
    expect(inTwice?.candidates.find((c) => c.label === "x")?.kind).toBe("parameter");
    expect(inTwice?.candidates.find((c) => c.label === "total")).toBeUndefined();
    const later = labels(at("‸\n    int later = 1;"));
    expect(later).not.toContain("later");
    expect(later).toContain("total");
  });

  it("prefix range", () => {
    expect(run(at("to‸"))?.replaceFrom).toBe(5);
  });

  it("user symbols hide libc", () => {
    const result = run(at("int free = 0;\n    ‸"));
    const frees = result?.candidates.filter((c) => c.label === "free");
    expect(frees?.map((c) => c.kind)).toEqual(["local"]);
  });

  it("mid-file incomplete statement", () => {
    const lines = doublySource.split("\n");
    lines.splice(14, 0, "    n->‸");
    expect(labels(lines.join("\n"), { triggerCharacter: ">" })).toEqual(["data", "prev", "next"]);
  });

  it("CRLF buffer", () => {
    const lf = run(at("head->‸"), { triggerCharacter: ">" });
    const crlf = run(at("head->‸").replace(/\n/g, "\r\n"), { triggerCharacter: ">" });
    expect(crlf?.candidates.map((c) => c.label)).toEqual(lf?.candidates.map((c) => c.label));
    expect(crlf?.replaceFrom).toBe(lf?.replaceFrom);
  });

  it("non-ASCII text before the caret", () => {
    const result = run(at('printf("✓π😀"); to‸'));
    expect(result?.replaceFrom).toBe(5 + 'printf("✓π😀"); '.length);
  });

  it("unclosed function", () => {
    const src = "typedef struct DNode { int data; struct DNode *prev, *next; } DNode;\nint main(void) {\n DNode *head = NULL;\n head->‸";
    expect(labels(src, { triggerCharacter: ">" })).toEqual(["data", "prev", "next"]);
  });
});

describe("completionsAt tag and typedef names (TL-040)", () => {
  const listed = (src: string, label: string) => run(src)?.candidates.filter((c) => c.label === label).map((c) => [c.kind, c.detail]);

  it("lists a typedef that renames its own tag once", () => {
    expect(listed(at("‸"), "DNode")).toEqual([["typedef", "typedef struct DNode DNode"]]);
    expect(listed("typedef enum Mode { ON } Mode;\nint main(void) {\n  ‸\n}", "Mode")).toEqual([["typedef", "typedef enum Mode Mode"]]);
  });

  it("keeps a tag whose same-named typedef means another type", () => {
    const src = "struct Item { int v; };\ntypedef struct Item *Item;\nint main(void) {\n  ‸\n}";
    expect(listed(src, "Item")).toEqual([
      ["struct", "struct Item"],
      ["typedef", "typedef struct Item *Item"],
    ]);
  });
});
