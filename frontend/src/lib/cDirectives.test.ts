import { describe, expect, it } from "vitest";
import { scanDirectives } from "./cDirectives";

describe("scanDirectives", () => {
  it("reads system and local includes", () => {
    expect(scanDirectives('#include <stdio.h>\n#  include  <stdlib.h>\n#include "util.h"').includes).toEqual([
      { header: "stdio.h", system: true, line: 1 },
      { header: "stdlib.h", system: true, line: 2 },
      { header: "util.h", system: false, line: 3 },
    ]);
  });

  it("reads object-like macros without trailing comments", () => {
    expect(scanDirectives("#define CAP 8 // capacity").macros).toEqual([{ name: "CAP", params: null, body: "8", line: 1 }]);
  });

  it("reads function-like and variadic macros", () => {
    expect(scanDirectives("#define MAX(a, b) ((a) > (b) ? (a) : (b))").macros[0]).toMatchObject({
      params: ["a", "b"],
      body: "((a) > (b) ? (a) : (b))",
    });
    expect(scanDirectives("#define LOG(fmt, ...) printf(fmt, __VA_ARGS__)").macros[0]?.params).toEqual(["fmt", "..."]);
  });

  it("needs the parenthesis right after the name for a function-like macro", () => {
    expect(scanDirectives("#define NOTFN (x)").macros[0]).toMatchObject({ params: null, body: "(x)" });
  });

  it("joins continuation lines", () => {
    expect(scanDirectives("#define SWAP(a, b) \\\n  do { int t = a; a = b; b = t; } while (0)").macros[0]).toMatchObject({
      line: 1,
      body: "do { int t = a; a = b; b = t; } while (0)",
    });
  });

  it("skips directives inside block comments", () => {
    expect(scanDirectives("/*\n#define HIDDEN 1\n*/").macros).toEqual([]);
  });

  it("ignores unterminated directives without throwing", () => {
    expect(scanDirectives("#define\n#include <std\n#include").includes).toEqual([]);
  });
});

describe("scanDirectives CRLF continuations (TL-040)", () => {
  it("does not read a directive out of a CRLF-continued string", () => {
    const { macros } = scanDirectives('char *s = "a\\\r\n#define FAKE 1";\r\n#define REAL 2\r\n');
    expect(macros.map((m) => m.name)).toEqual(["REAL"]);
  });
});
