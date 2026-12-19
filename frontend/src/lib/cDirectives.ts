/**
 * A lightweight scanner for the two preprocessor directives editor features care about:
 * `#include` and `#define`. It honours comments, string and char literals and `\`-continued
 * lines, tolerates unterminated input, and never throws. Conditional compilation is ignored:
 * every directive in the buffer is reported.
 */

export interface IncludeDirective {
  header: string;
  /** `<header>` rather than `"header"`. */
  system: boolean;
  line: number;
}

/** `params` is null for object-like macros; a variadic macro ends with `"..."`. */
export interface MacroDefinition {
  name: string;
  params: string[] | null;
  body: string;
  line: number;
}

export interface Directives {
  includes: IncludeDirective[];
  macros: MacroDefinition[];
}

const isBlank = (c: string | undefined): boolean =>
  c === " " || c === "\t" || c === "\r" || c === "\f" || c === "\v";
const IDENTIFIER = /^[A-Za-z_]\w*$/;

/** Offset just past the literal opened by the quote at `i`; literals end at an unescaped newline (LF or CRLF). */
function skipLiteral(code: string, i: number): number {
  const quote = code[i];
  let k = i + 1;
  while (k < code.length && code[k] !== quote && code[k] !== "\n") {
    if (code[k] === "\\" && k + 1 < code.length) k += code[k + 1] === "\r" && code[k + 2] === "\n" ? 2 : 1;
    k += 1;
  }
  return code[k] === quote ? k + 1 : k;
}

/** True when the newline at `i` is escaped by a `\` (optionally followed by `\r`). */
function isContinued(code: string, i: number): boolean {
  const before = code[i - 1] === "\r" ? i - 2 : i - 1;
  return code[before] === "\\";
}

/**
 * Reads the logical directive line that starts at the `#` at `start`: continuations are
 * joined, comments become a single space (a block comment may run over several lines), and
 * literals are copied verbatim. Returns the text and the offset of the terminating newline.
 */
function readDirective(code: string, start: number): { text: string; end: number } {
  let text = "";
  let i = start;
  while (i < code.length) {
    const ch = code[i] ?? "";
    if (ch === "\n") {
      if (!isContinued(code, i)) break;
      i += 1;
      continue;
    }
    if (ch === "\\" && (code[i + 1] === "\n" || (code[i + 1] === "\r" && code[i + 2] === "\n"))) {
      text += " ";
      i += 1;
      continue;
    }
    if (ch === "/" && code[i + 1] === "/") {
      while (i < code.length && !(code[i] === "\n" && !isContinued(code, i))) i += 1;
      break;
    }
    if (ch === "/" && code[i + 1] === "*") {
      const close = code.indexOf("*/", i + 2);
      i = close < 0 ? code.length : close + 2;
      text += " ";
      continue;
    }
    if (ch === '"' || ch === "'") {
      const end = skipLiteral(code, i);
      text += code.slice(i, end);
      i = end;
      continue;
    }
    text += ch === "\r" ? "" : ch;
    i += 1;
  }
  return { text, end: i };
}

function parseInclude(rest: string, line: number): IncludeDirective | null {
  const match = /^<([^>]+)>/.exec(rest) ?? /^"([^"]+)"/.exec(rest);
  const header = match?.[1]?.trim();
  if (!match || !header) return null;
  return { header, system: rest.startsWith("<"), line };
}

function parseDefine(rest: string, line: number): MacroDefinition | null {
  const name = /^[A-Za-z_]\w*/.exec(rest)?.[0];
  if (!name) return null;
  const after = rest.slice(name.length);
  if (!after.startsWith("(")) return { name, params: null, body: after.trim(), line };
  const close = after.indexOf(")");
  if (close < 0) return null;
  const inner = after.slice(1, close).trim();
  const params = inner === "" ? [] : inner.split(",").map((p) => p.trim());
  if (params.some((p, k) => !(IDENTIFIER.test(p) || (p === "..." && k === params.length - 1)))) return null;
  return { name, params, body: after.slice(close + 1).trim(), line };
}

export function scanDirectives(code: string): Directives {
  const includes: IncludeDirective[] = [];
  const macros: MacroDefinition[] = [];
  let line = 1;
  let atLineStart = true;
  let i = 0;
  const advanceTo = (end: number): void => {
    for (let k = code.indexOf("\n", i); k >= 0 && k < end; k = code.indexOf("\n", k + 1)) line += 1;
    i = end;
  };
  while (i < code.length) {
    const ch = code[i];
    if (ch === "\n") {
      line += 1;
      atLineStart = true;
      i += 1;
      continue;
    }
    if (isBlank(ch)) {
      i += 1;
      continue;
    }
    if (ch === "/" && code[i + 1] === "/") {
      const end = code.indexOf("\n", i);
      advanceTo(end < 0 ? code.length : end);
      continue;
    }
    if (ch === "/" && code[i + 1] === "*") {
      const close = code.indexOf("*/", i + 2);
      advanceTo(close < 0 ? code.length : close + 2);
      continue;
    }
    if (ch === "#" && atLineStart) {
      const directiveLine = line;
      const { text, end } = readDirective(code, i + 1);
      const match = /^\s*(\w+)\s*(.*)$/s.exec(text);
      const rest = (match?.[2] ?? "").trim();
      if (match?.[1] === "include") {
        const include = parseInclude(rest, directiveLine);
        if (include) includes.push(include);
      } else if (match?.[1] === "define") {
        const macro = parseDefine(rest, directiveLine);
        if (macro) macros.push(macro);
      }
      advanceTo(end);
      continue;
    }
    atLineStart = false;
    if (ch === '"' || ch === "'") {
      advanceTo(skipLiteral(code, i));
      continue;
    }
    i += 1;
  }
  return { includes, macros };
}
