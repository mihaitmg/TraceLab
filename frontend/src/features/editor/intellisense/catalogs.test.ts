import { describe, expect, it } from "vitest";
import type { IncludeDirective } from "../../../lib/cDirectives";
import { C_DIRECTIVES, C_SNIPPETS } from "./cSnippets";
import { formatDeclaration, formatSignature } from "./declarations";
import { isIncluded, LIBC_HEADERS, LIBC_SYMBOLS, libcSignature, libcSymbol } from "./libcCatalog";

const REQUIRED_FUNCTIONS = [
  "malloc", "calloc", "realloc", "free", "memcpy", "memmove", "memset", "memcmp", "strlen", "strcmp", "strncmp",
  "strcpy", "strncpy", "printf", "fprintf", "sprintf", "snprintf", "scanf", "fgets", "qsort", "bsearch", "abs",
  "labs", "sqrt", "pow", "assert", "exit",
];
const REQUIRED_OTHERS = [
  "size_t", "NULL", "EOF", "INT_MAX", "INT_MIN", "bool", "true", "false",
  "int8_t", "int16_t", "int32_t", "int64_t", "uint8_t", "uint16_t", "uint32_t", "uint64_t",
];

const symbol = (name: string) => {
  const found = libcSymbol(name);
  if (!found) throw new Error(`missing ${name}`);
  return found;
};
const include = (header: string, system = true): IncludeDirective => ({ header, system, line: 1 });

describe("libc catalog", () => {
  it("covers the spec's required symbols", () => {
    for (const name of [...REQUIRED_FUNCTIONS, ...REQUIRED_OTHERS]) expect(libcSymbol(name), name).toBeDefined();
  });

  it("is consistent", () => {
    expect(LIBC_HEADERS).toEqual([
      "stdio.h", "stdlib.h", "string.h", "stdbool.h", "stdint.h", "stddef.h", "limits.h",
      "math.h", "ctype.h", "assert.h", "errno.h", "time.h", "float.h", "inttypes.h",
    ]);
    const names = LIBC_SYMBOLS.map((s) => s.name);
    expect(new Set(names).size).toBe(names.length);
    for (const s of LIBC_SYMBOLS) {
      expect(s.headers.length, s.name).toBeGreaterThan(0);
      for (const h of s.headers) expect(LIBC_HEADERS, s.name).toContain(h);
      expect(s.doc.length, s.name).toBeGreaterThan(0);
      expect(s.doc.length, s.name).toBeLessThanOrEqual(100);
      expect(s.doc, s.name).not.toContain("\n");
    }
    const headers = ["stdio.h", "stdlib.h", "string.h", "math.h", "ctype.h", "assert.h", "stdint.h", "stddef.h", "stdbool.h", "limits.h", "time.h", "errno.h"];
    for (const h of headers) expect(LIBC_SYMBOLS.some((s) => s.headers.includes(h)), h).toBe(true);
    expect(symbol("NULL").headers).toEqual(["stddef.h", "stdio.h", "stdlib.h", "string.h", "time.h"]);
    expect(symbol("size_t").headers).toEqual(["stddef.h", "stdio.h", "stdlib.h", "string.h", "time.h"]);
  });

  it("every prototype parses under its own name", () => {
    for (const s of LIBC_SYMBOLS) {
      if (s.kind === "function") expect(s.prototype, s.name).not.toBeNull();
      if (s.prototype !== null) expect(libcSignature(s)?.name, s.name).toBe(s.name);
    }
    expect(symbol("assert")).toMatchObject({ kind: "macro", prototype: "void assert(int expression)" });
    expect(libcSignature(symbol("malloc"))).toBe(libcSignature(symbol("malloc")));
    expect(libcSignature(symbol("NULL"))).toBeNull();
  });

  it("pins exact signatures", () => {
    expect(formatSignature(libcSignature(symbol("malloc"))!).label).toBe("void *malloc(size_t size)");
    expect(libcSignature(symbol("memcpy"))?.params.map((p) => p.type.text)).toEqual(["void *", "const void *", "size_t"]);
    const qsort = libcSignature(symbol("qsort"))!;
    expect(qsort.params).toHaveLength(4);
    const compar = qsort.params[3]!;
    expect(formatDeclaration(compar.type, compar.name)).toBe("int (*compar)(const void *, const void *)");
    expect(REQUIRED_FUNCTIONS.filter((name) => libcSignature(symbol(name))?.variadic)).toEqual(["printf", "fprintf", "sprintf", "snprintf", "scanf"]);
    expect(libcSignature(symbol("localtime"))?.returnType).toMatchObject({ base: "struct tm", pointers: 1 });
  });

  it("knows which headers are included", () => {
    expect(isIncluded(symbol("NULL"), [include("stdlib.h")])).toBe(true);
    expect(isIncluded(symbol("memcpy"), [include("stdio.h")])).toBe(false);
    expect(isIncluded(symbol("memcpy"), [include("string.h", false)])).toBe(false);
    expect(isIncluded(symbol("memcpy"), [include("string.h")])).toBe(true);
  });
});

describe("directives and snippets", () => {
  it("lists directives in order", () => {
    expect(C_DIRECTIVES).toEqual(["include", "define", "ifdef", "ifndef", "endif", "if", "else", "elif", "undef", "pragma"]);
  });

  it("lists the snippets", () => {
    expect(C_SNIPPETS.map((s) => s.label)).toEqual(["for", "while", "if", "ifelse", "switch", "struct", "typedef struct", "main"]);
  });

  it("writes well-formed snippet bodies", () => {
    const placeholder = /\$\{\d+(:[^}]*)?\}|\$\d+/g;
    for (const { label, body, detail } of C_SNIPPETS) {
      expect(body, label).toContain("$0");
      expect(detail.length, label).toBeGreaterThan(0);
      const count = (c: string) => body.split(c).length - 1;
      expect(count("{"), label).toBe(count("}"));
      expect(count("("), label).toBe(count(")"));
      expect(body.replace(placeholder, ""), label).not.toContain("$");
    }
  });
});
