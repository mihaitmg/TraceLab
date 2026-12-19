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

describe("lexC CRLF continuations and directive comments (TL-040)", () => {
  it("keeps a CRLF line continuation inside a string or char literal", () => {
    const tokens = lexC('s = "abc\\\r\ndef";\r\nc = \'\\\r\nx\';\r\nint x;');
    expect(tokens.map((t) => t.text)).toEqual(["s", "=", ";", "c", "=", ";", "int", "x", ";"]);
    expect(tokens.find((t) => t.text === "x")).toMatchObject({ line: 5, column: 5 });
  });

  it("skips a block comment that runs past the directive line", () => {
    const tokens = lexC("#define TWO 2 /* two\n * more */\nint x;");
    expect(tokens.map((t) => t.text)).toEqual(["int", "x", ";"]);
    expect(tokens[0]).toMatchObject({ line: 3, column: 1 });
  });

  it("does not open a comment inside a directive's literal", () => {
    expect(lexC('#define OPEN "/*"\nint x;\n#define CLOSE \'*\'/2\nint y;').map((t) => t.text)).toEqual(["int", "x", ";", "int", "y", ";"]);
  });

  it("ends a directive at its // comment without opening a block comment or literal in it", () => {
    const main = ["int", "main", "(", "void", ")", "{", "}"];
    const block = lexC("#define MASK 0xFF // /* mask low byte\nint main(void) {}");
    expect(block.map((t) => t.text)).toEqual(main);
    expect(block[0]).toMatchObject({ line: 2, column: 1 });
    expect(lexC('#define A 1 // don\'t break "\nint main(void) {}').map((t) => t.text)).toEqual(main);
  });

  it("follows a line continuation inside a directive's // comment", () => {
    const tokens = lexC('#define B 2 // note \\\n still comment /* "\nint main(void) {}');
    expect(tokens.map((t) => t.text)).toEqual(["int", "main", "(", "void", ")", "{", "}"]);
    expect(tokens[0]).toMatchObject({ line: 3, column: 1 });
  });

  it("keeps a # after a multi-line block comment off the line start", () => {
    const tokens = lexC("int x; /* one\n two */ # define Q 1\nint y;");
    expect(tokens.map((t) => t.text)).toEqual(["int", "x", ";", "#", "define", "Q", "1", "int", "y", ";"]);
    expect(lexC("/* lead\n */ #define Q 1\nint y;").map((t) => t.text)).toEqual(["int", "y", ";"]);
  });
});
