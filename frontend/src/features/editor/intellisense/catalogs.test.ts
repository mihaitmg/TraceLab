import { describe, expect, it } from "vitest";
import { withCursor } from "../../../test/cursor";
import { completionsAt } from "./completions";
import { C_DIRECTIVES, C_SNIPPETS } from "./cSnippets";
import { formatDeclaration, formatSignature } from "./declarations";
import { LIBC_HEADERS, LIBC_SYMBOLS, libcSignature, libcSymbol } from "./libcCatalog";

/** The spec's required families, header by header. */
const REQUIRED: Record<string, readonly string[]> = {
  "stdio.h": [
    "fopen", "fclose", "fflush", "fread", "fwrite", "fseek", "ftell", "rewind", "feof", "ferror", "clearerr", "fgetc",
    "fgets", "fputc", "fputs", "getc", "getchar", "putc", "putchar", "ungetc", "puts", "perror", "printf", "fprintf",
    "sprintf", "snprintf", "vprintf", "vfprintf", "vsprintf", "vsnprintf", "scanf", "fscanf", "sscanf", "remove",
    "rename", "tmpfile", "getline", "getdelim", "asprintf", "dprintf", "FILE", "EOF", "stdin", "stdout", "stderr",
    "SEEK_SET", "SEEK_CUR", "SEEK_END",
  ],
  "stdlib.h": [
    "atoi", "atol", "atoll", "atof", "strtol", "strtoul", "strtoll", "strtoull", "strtod", "strtof", "strtold", "malloc",
    "calloc", "realloc", "free", "exit", "qsort", "bsearch", "abs", "labs", "rand", "srand", "EXIT_SUCCESS", "RAND_MAX",
  ],
  "string.h": [
    "strchr", "strrchr", "strstr", "strpbrk", "strspn", "strcspn", "strtok", "strerror", "memchr", "memcpy", "memmove",
    "memset", "memcmp", "strlen", "strcmp", "strncmp", "strcpy", "strncpy", "strcat", "strncat", "strdup", "strndup",
    "strnlen", "strtok_r",
  ],
  "strings.h": ["strcasecmp", "strncasecmp", "ffs"],
  "math.h": [
    "sin", "cos", "tan", "asin", "acos", "atan", "atan2", "sinh", "cosh", "tanh", "exp", "exp2", "log", "log2", "log10",
    "pow", "sqrt", "cbrt", "hypot", "ceil", "floor", "trunc", "round", "lround", "llround", "fabs", "fmod", "remainder",
    "fmin", "fmax", "fma", "isnan", "isinf", "isfinite", "signbit", "INFINITY", "NAN", "HUGE_VAL",
  ],
  "ctype.h": [
    "isalnum", "isalpha", "isblank", "iscntrl", "isdigit", "isgraph", "islower", "isprint", "ispunct", "isspace",
    "isupper", "isxdigit", "tolower", "toupper",
  ],
  "stdint.h": ["int8_t", "int16_t", "int32_t", "int64_t", "uint8_t", "uint16_t", "uint32_t", "uint64_t", "intptr_t", "uintptr_t", "intmax_t", "uintmax_t", "SIZE_MAX", "INT32_MAX"],
  "inttypes.h": ["strtoimax", "strtoumax", "imaxabs", "imaxdiv", "PRId32", "PRIu64", "PRIx64", "SCNd32"],
  "limits.h": ["CHAR_BIT", "INT_MIN", "INT_MAX", "UINT_MAX", "LONG_MAX", "LLONG_MAX", "ULLONG_MAX"],
  "float.h": ["FLT_MAX", "FLT_EPSILON", "DBL_MAX", "DBL_MIN", "DBL_EPSILON", "LDBL_MAX"],
  "time.h": ["time", "clock", "difftime", "mktime", "localtime", "gmtime", "strftime", "time_t", "clock_t", "CLOCKS_PER_SEC"],
  "errno.h": ["errno", "EDOM", "ERANGE", "EILSEQ"],
  "assert.h": ["assert"],
  "stdbool.h": ["bool", "true", "false"],
  "stddef.h": ["size_t", "NULL", "ptrdiff_t", "offsetof"],
  "stdarg.h": ["va_list", "va_start", "va_arg", "va_end", "va_copy"],
};
/** Internal, unsafe, or blocked by the sandbox. */
const EXCLUDED = ["gets", "tmpnam", "system", "fork", "execv", "execvp", "execl", "socket", "kill", "_Exit", "__assert_fail"];

const symbol = (name: string) => {
  const found = libcSymbol(name);
  if (!found) throw new Error(`missing ${name}`);
  return found;
};
const label = (name: string) => formatSignature(libcSignature(symbol(name))!).label;
const complete = (source: string) => completionsAt({ file: "t.c", ...withCursor(source), readOnly: false, triggerCharacter: null });

/** Whether completion offers libc `name` as declared by the `include` line (tier 3), not as missing (tier 5). */
function included(include: string, name: string): boolean {
  const candidate = complete(`${include}\nint main(void) {\n    ‸\n}`)?.candidates.find((c) => c.label === name);
  if (!candidate) throw new Error(`${name} is not offered`);
  return candidate.sortText.startsWith("3-");
}

describe("libc catalog", () => {
  it("covers the spec's required families under their headers", () => {
    for (const [header, names] of Object.entries(REQUIRED)) {
      for (const name of names) expect(libcSymbol(name)?.headers, name).toContain(header);
    }
  });

  it("leaves out internal, unsafe and sandbox-blocked names", () => {
    for (const name of EXCLUDED) expect(libcSymbol(name), name).toBeUndefined();
    for (const s of LIBC_SYMBOLS) expect(s.name, s.name).toMatch(/^[A-Za-z]\w*$/);
  });

  it("is consistent", () => {
    expect(LIBC_HEADERS).toEqual([
      "stdio.h", "stdlib.h", "string.h", "stdbool.h", "stdint.h", "stddef.h", "limits.h",
      "math.h", "ctype.h", "assert.h", "errno.h", "time.h", "float.h", "inttypes.h", "stdarg.h", "strings.h",
    ]);
    const names = LIBC_SYMBOLS.map((s) => s.name);
    expect(names.filter((name, k) => names.indexOf(name) !== k)).toEqual([]);
    for (const s of LIBC_SYMBOLS) {
      expect(s.headers.length, s.name).toBeGreaterThan(0);
      expect(new Set(s.headers).size, s.name).toBe(s.headers.length);
      for (const h of s.headers) expect(LIBC_HEADERS, s.name).toContain(h);
      expect(s.doc.length, s.name).toBeGreaterThan(0);
      expect(s.doc.length, s.name).toBeLessThanOrEqual(100);
      expect(s.doc, s.name).not.toContain("\n");
      expect(s.doc, s.name).toMatch(/\.$/);
    }
    for (const h of LIBC_HEADERS) expect(LIBC_SYMBOLS.some((s) => s.headers.includes(h)), h).toBe(true);
    expect(symbol("NULL").headers).toEqual(["stddef.h", "stdio.h", "stdlib.h", "string.h", "time.h"]);
    expect(symbol("size_t").headers).toEqual(["stddef.h", "stdio.h", "stdlib.h", "string.h", "time.h"]);
    expect(symbol("strcasecmp").headers).toEqual(["strings.h"]);
    expect(symbol("uint32_t").headers).toEqual(["stdint.h", "inttypes.h"]);
    expect(symbol("PRId32").headers).toEqual(["inttypes.h"]);
  });

  it("every prototype parses under its own name and formats back unchanged", () => {
    for (const s of LIBC_SYMBOLS) {
      if (s.kind === "function") expect(s.prototype, s.name).not.toBeNull();
      if (s.kind === "type" || s.kind === "constant") expect(s.prototype, s.name).toBeNull();
      if (s.prototype === null) continue;
      expect(s.prototype, s.name).not.toMatch(/\brestrict\b|__/);
      const signature = libcSignature(s);
      expect(signature?.name, s.name).toBe(s.name);
      expect(formatSignature(signature!).label, s.name).toBe(s.prototype);
    }
    expect(symbol("assert")).toMatchObject({ kind: "macro", prototype: "void assert(int expression)" });
    expect(libcSignature(symbol("malloc"))).toBe(libcSignature(symbol("malloc")));
    expect(libcSignature(symbol("NULL"))).toBeNull();
  });

  it("pins exact signatures", () => {
    expect(label("malloc")).toBe("void *malloc(size_t size)");
    expect(label("strtoul")).toBe("unsigned long strtoul(const char *str, char **endptr, int base)");
    expect(label("strtoull")).toBe("unsigned long long strtoull(const char *str, char **endptr, int base)");
    expect(label("strcasecmp")).toBe("int strcasecmp(const char *s1, const char *s2)");
    expect(label("strdup")).toBe("char *strdup(const char *s)");
    expect(label("getline")).toBe("ssize_t getline(char **lineptr, size_t *n, FILE *stream)");
    expect(label("va_start")).toBe("void va_start(va_list ap, last)");
    expect(label("fseek")).toBe("int fseek(FILE *stream, long offset, int whence)");
    expect(label("atan2")).toBe("double atan2(double y, double x)");
    expect(symbol("va_start").kind).toBe("macro");
    expect(libcSignature(symbol("memcpy"))?.params.map((p) => p.type.text)).toEqual(["void *", "const void *", "size_t"]);
    expect(libcSignature(symbol("strtoull"))?.returnType).toMatchObject({ base: "unsigned long long", pointers: 0 });
    const qsort = libcSignature(symbol("qsort"))!;
    expect(qsort.params).toHaveLength(4);
    const compar = qsort.params[3]!;
    expect(formatDeclaration(compar.type, compar.name)).toBe("int (*compar)(const void *, const void *)");
    const variadic = LIBC_SYMBOLS.filter((s) => libcSignature(s)?.variadic).map((s) => s.name).sort();
    expect(variadic).toEqual(["asprintf", "dprintf", "fprintf", "fscanf", "printf", "scanf", "snprintf", "sprintf", "sscanf"]);
    expect(libcSignature(symbol("localtime"))?.returnType).toMatchObject({ base: "struct tm", pointers: 1 });
  });

  it("knows which headers are included", () => {
    expect(included("#include <stdlib.h>", "NULL")).toBe(true);
    expect(included("#include <stdio.h>", "memcpy")).toBe(false);
    expect(included('#include "string.h"', "memcpy")).toBe(false);
    expect(included("#include <string.h>", "memcpy")).toBe(true);
    expect(included("#include <string.h>", "strcasecmp")).toBe(false);
    expect(included("#include <strings.h>", "strcasecmp")).toBe(true);
  });

  it("lets #include <inttypes.h> satisfy the <stdint.h> names", () => {
    expect(included("#include <inttypes.h>", "uint32_t")).toBe(true);
    expect(included("#include <inttypes.h>", "SIZE_MAX")).toBe(true);
    expect(included("#include <stdint.h>", "PRId32")).toBe(false);
    const candidates = complete("#include <inttypes.h>\nint main(void) {\n    ‸\n}")?.candidates ?? [];
    const uint32 = candidates.find((c) => c.label === "uint32_t");
    expect(uint32).toMatchObject({ kind: "libcType", detail: "<inttypes.h> type" });
    expect(uint32?.sortText.startsWith("3-")).toBe(true);
    expect(uint32?.documentation).not.toMatch(/Requires/);
  });

  it("completes <strings.h> and <stdarg.h> inside #include <", () => {
    const labels = complete("#include <str‸")?.candidates.map((c) => c.label);
    expect(labels).toContain("strings.h");
    expect(labels).toContain("stdarg.h");
    const candidates = complete("#include <strings.h>\nint main(void) {\n    ‸\n}")?.candidates ?? [];
    expect(candidates.find((c) => c.label === "strcasecmp")).toMatchObject({ kind: "libcFunction", detail: "<strings.h> int strcasecmp(const char *s1, const char *s2)" });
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
