import { describe, expect, it } from "vitest";
import { withCursor } from "../test/cursor";
import { cursorContext } from "./cCursor";

const ctx = (src: string) => {
  const { code, line, column } = withCursor(src);
  return cursorContext(code, line, column);
};

describe("cursorContext", () => {
  it("classifies comments, strings and char literals", () => {
    expect(ctx("int x; // no‸te").lexical).toBe("comment");
    expect(ctx("/* a\n b ‸ */").lexical).toBe("comment");
    expect(ctx("/* a */ b‸").lexical).toBe("code");
    expect(ctx('s = "a, \\"b ‸"').lexical).toBe("string");
    expect(ctx("c = '{‸'").lexical).toBe("char");
    expect(ctx("// don't\nint y = 1; y‸").lexical).toBe("code");
  });

  it("reads directive contexts", () => {
    expect(ctx("#inc‸")).toEqual({ lexical: "code", directive: { kind: "name", prefix: "inc" } });
    expect(ctx("  #  ‸").directive).toEqual({ kind: "name", prefix: "" });
    expect(ctx("#include <st‸").directive).toEqual({ kind: "include", prefix: "st", closed: false });
    expect(ctx("#include <st‸dio.h>").directive).toEqual({ kind: "include", prefix: "st", closed: true });
    expect(ctx('#include "ut‸').lexical).toBe("string");
    expect(ctx("#define X 1 ‸").directive).toEqual({ kind: "body" });
    expect(ctx("x = a # b‸").directive).toBeNull();
    expect(ctx("// #inc‸")).toEqual({ lexical: "comment", directive: null });
  });

  it("CRLF and UTF-16", () => {
    expect(ctx("int a;\r\n// x\r\nb‸").lexical).toBe("code");
    const cursor = withCursor('s = "✓π😀"; t‸');
    expect(cursor.column).toBe(14);
    expect(cursorContext(cursor.code, cursor.line, cursor.column)).toEqual({ lexical: "code", directive: null });
  });

  it("unterminated string ends at the newline", () => {
    expect(ctx('s = "abc\nint y‸').lexical).toBe("code");
  });
});

describe("cursorContext CRLF continuations (TL-040)", () => {
  it("keeps a CRLF-continued string open across the line break", () => {
    expect(ctx('s = "a\\\r\nb"; x‸').lexical).toBe("code");
    expect(ctx('s = "a\\\r\nb‸"').lexical).toBe("string");
  });
});

describe("cursorContext multi-line block comments (TL-040)", () => {
  it("keeps a directive open across a block comment that spans lines", () => {
    expect(ctx("#define A 1 /* one\n two */ 2‸")).toEqual({ lexical: "code", directive: { kind: "body" } });
  });

  it("does not start a line after a block comment that spans lines", () => {
    expect(ctx("int x; /* one\n two */ #inc‸").directive).toBeNull();
  });

  it("keeps the line start a block comment began at", () => {
    expect(ctx("/* lead\n */ #inc‸").directive).toEqual({ kind: "name", prefix: "inc" });
  });
});
