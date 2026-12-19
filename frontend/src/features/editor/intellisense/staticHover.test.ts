import { describe, expect, it, vi } from "vitest";
import { withCursor } from "../../../test/cursor";
import { markdownText } from "../markdown";
import { pickHover, staticHoverAt } from "./staticHover";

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

/** Hovers the word that starts at the caret. */
function hover(src: string): string | null {
  const { code, line, column } = withCursor(src);
  const lineText = code.split("\n")[line - 1] ?? "";
  const word = /^\w+/.exec(lineText.slice(column - 1))?.[0] ?? "";
  return staticHoverAt({ file: "t.c", code, line, word, wordStart: column });
}

describe("pickHover", () => {
  it("runtime values take precedence", () => {
    const fallback = vi.fn(() => "static");
    expect(pickHover("rt", fallback)).toBe("rt");
    expect(fallback).not.toHaveBeenCalled();
    expect(pickHover(null, () => "s")).toBe("s");
    expect(pickHover(null, () => null)).toBeNull();
  });
});

describe("staticHoverAt", () => {
  it("declarations", () => {
    const head = hover(at("‸head;"));
    expect(head).toContain("```c\nDNode *head\n```");
    expect(head).toContain(markdownText("local in main()"));
    expect(hover(FIXTURE.replace("DNode *head", "DNode *‸head").replace("@@", ""))).toContain("```c\nDNode *head\n```");
    expect(hover(FIXTURE.replace("return x * 2", "return ‸x * 2").replace("@@", ""))).toContain(markdownText("parameter of twice()"));
    expect(hover(at("‸counter;"))).toContain("global");
    expect(hover(at("‸twice(1);"))).toContain("```c\nint twice(int x)\n```");
    expect(hover(at("‸CAP;"))).toContain("```c\n#define CAP 8\n```");
    expect(hover(at("‸MAX(1, 2);"))).toContain("```c\n#define MAX(a, b) ((a) > (b) ? (a) : (b))\n```");
    expect(hover(at("‸RED;"))).toContain("enum Color");
  });

  it("members, tags and typedefs", () => {
    const next = hover(at("head->‸next;"));
    expect(next).toContain("```c\nstruct DNode *next\n```");
    expect(next).toContain("member of struct DNode");
    expect(hover(at("head->‸missing;"))).toBeNull();
    const tag = hover(at("struct ‸DNode *p;"));
    expect(tag).toContain("struct DNode {\n    int data;\n    struct DNode *prev;\n    struct DNode *next;\n}");
    expect(hover(at("‸DNode *q;"))).toContain("```c\ntypedef struct DNode DNode\n```");
    expect(hover(at("enum ‸Color c;"))).toContain("enum Color { RED, GREEN }");
  });

  it("libc", () => {
    const malloc = hover(at("‸malloc(1);"));
    expect(malloc).toContain("void *malloc(size_t size)");
    expect(malloc).toContain(markdownText("Allocates size bytes of uninitialized memory; NULL on failure."));
    expect(malloc).toContain("<stdlib.h>");
    expect(malloc).not.toContain("not included");
    const memcpy = hover(at("‸memcpy(a, b, 1);"));
    expect(memcpy).toContain("<string.h>");
    expect(memcpy).toContain("not included");
    expect(hover(at("‸NULL;"))).toContain("<stdio.h>");
  });

  it("pointers to arrays", () => {
    expect(hover(at("int (*grid)[4] = 0;\n    (*‸grid)[1] = 0;"))).toContain("```c\nint (*grid)[4]\n```");
    expect(hover(at("int (*mat)[3][4] = 0;\n    ‸mat[0][1][2] = 0;"))).toContain("```c\nint (*mat)[3][4]\n```");
    const withF = FIXTURE.replace("int counter = 0;", "void f(int (*p)[4]) { (*p)[0] = 1; }");
    expect(hover(withF.replace("@@", "‸f(0);"))).toContain("```c\nvoid f(int (*p)[4])\n```");
    const param = hover(withF.replace("{ (*p)[0]", "{ (*‸p)[0]").replace("@@", ""));
    expect(param).toContain("```c\nint (*p)[4]\n```");
    expect(param).toContain(markdownText("parameter of f()"));
    const member = hover(at("struct DNode (*rows)[4] = 0;\n    (*rows)[1].‸data = 0;"));
    expect(member).toContain("```c\nint data\n```");
    expect(member).toContain("member of struct DNode");
  });

  it("user symbols win over libc", () => {
    const src = FIXTURE.replace("int counter = 0;", "int abs(int v) { return v; }").replace("@@", "‸abs(1);");
    expect(hover(src)).toContain("```c\nint abs(int v)\n```");
  });

  it("nothing for keywords, numbers, comments and strings", () => {
    for (const text of ["‸int y;", "‸return 0;", "‸42;", "// ‸head", 's = "‸head";']) expect(hover(at(text)), text).toBeNull();
  });

  it("fences outlast backticks", () => {
    const markdown = hover('#define Q "```"\nint main(void) { ‸Q; }');
    expect(markdown).toMatch(/^````+c\n/);
    expect(markdown).toContain('#define Q "```"');
  });
});

describe("staticHoverAt parameter declarators (TL-040)", () => {
  it("hovers a parameter named like its struct tag as the parameter", () => {
    const src = "struct item { int v; };\nvoid f(struct item *‸item) {\n  item->v = 1;\n}";
    const shown = hover(src);
    expect(shown).toContain("```c\nstruct item *item\n```");
    expect(shown).toContain(markdownText("parameter of f()"));
  });
});
