import { describe, expect, it } from "vitest";
import { lexC, tokensOnLine } from "./cLexer";

describe("lexC", () => {
  it("skips comments, strings, char literals and directives", () => {
    const tokens = lexC(`#define OPEN {\nchar c = '{'; /* { */ s = "}\\"}"; // }\nint x;`);
    expect(tokens.map((t) => t.text)).toEqual(["char", "c", "=", ";", "s", "=", ";", "int", "x", ";"]);
    expect(tokens.find((t) => t.text === "x")).toMatchObject({ line: 3, column: 5 });
  });

  it("reads escaped quotes inside char literals", () => {
    expect(lexC(`q = '\\''; r = 1;`).map((t) => t.text)).toEqual(["q", "=", ";", "r", "=", "1", ";"]);
  });

  it("keeps -> and numbers whole", () => {
    expect(lexC("p->next = 0x1F;").map((t) => [t.kind, t.text])).toEqual([
      ["identifier", "p"],
      ["punct", "->"],
      ["identifier", "next"],
      ["punct", "="],
      ["number", "0x1F"],
      ["punct", ";"],
    ]);
  });

  it("reads exponents, suffixes and leading-dot floats as one number", () => {
    expect(lexC("x = 1e5f + .5;").map((t) => t.text)).toEqual(["x", "=", "1e5f", "+", ".5", ";"]);
  });

  it("follows directive continuations", () => {
    expect(lexC("#define M(a) \\\n  { a }\nint y;").map((t) => t.text)).toEqual(["int", "y", ";"]);
  });

  it("treats a # that is not first on its line as punctuation", () => {
    expect(lexC("a # b").map((t) => t.text)).toEqual(["a", "#", "b"]);
  });

  it("spans multi-line block comments", () => {
    expect(lexC("/* {\n } */ z;")).toEqual([
      { kind: "identifier", text: "z", line: 2, column: 7 },
      { kind: "punct", text: ";", line: 2, column: 8 },
    ]);
  });

  it("selects the tokens of one line", () => {
    const tokens = lexC("int a;\nint b;\n");
    expect(tokensOnLine(tokens, 2).map((t) => t.text)).toEqual(["int", "b", ";"]);
    expect(tokensOnLine(tokens, 3)).toEqual([]);
  });
});
