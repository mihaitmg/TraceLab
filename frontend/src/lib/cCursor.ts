/**
 * The lexical context of a caret in C source: whether it sits in code, a comment, a string or
 * a char literal, and where on a preprocessor directive line it is. The scan follows the same
 * rules as `lexC`, so editor features agree with the token stream about what is code.
 */

export type LexicalKind = "code" | "comment" | "string" | "char";

export type DirectiveContext =
  /** After `#`, on the directive name: `#inc‸`. */
  | { kind: "name"; prefix: string }
  /** Inside `#include <…`: `#include <st‸`. `closed` when a `>` follows on the line. */
  | { kind: "include"; prefix: string; closed: boolean }
  /** Anywhere else on a directive line. */
  | { kind: "body" };

export interface CursorContext {
  lexical: LexicalKind;
  directive: DirectiveContext | null;
}

const isBlank = (c: string | undefined): boolean =>
  c === " " || c === "\t" || c === "\r" || c === "\f" || c === "\v";
const INCLUDE_PREFIX_CHAR = /[\w./-]/;

/** Converts a 1-based `(line, column)` into a string offset, clamped to the code. */
function offsetOf(code: string, line: number, column: number): number {
  let offset = 0;
  for (let l = 1; l < line; l += 1) {
    const newline = code.indexOf("\n", offset);
    if (newline < 0) return code.length;
    offset = newline + 1;
  }
  const lineEnd = code.indexOf("\n", offset);
  const limit = lineEnd < 0 ? code.length : lineEnd;
  return Math.min(offset + Math.max(column - 1, 0), limit);
}

/** True when the newline at `i` is escaped by a `\` (optionally followed by `\r`). */
function isContinued(code: string, i: number): boolean {
  const before = code[i - 1] === "\r" ? i - 2 : i - 1;
  return code[before] === "\\";
}

/**
 * Lexical kind at `caret`, plus the offset of the `#` that opens the caret's directive line
 * (null when the caret is not on a directive line).
 */
function scan(code: string, caret: number): { lexical: LexicalKind; hash: number | null } {
  let i = 0;
  let hash: number | null = null;
  let atLineStart = true;
  const newline = (at: number): void => {
    atLineStart = true;
    if (hash !== null && !isContinued(code, at)) hash = null;
  };
  while (i < caret) {
    const ch = code[i];
    if (ch === "\n") {
      newline(i);
      i += 1;
      continue;
    }
    if (isBlank(ch)) {
      i += 1;
      continue;
    }
    const next = code[i + 1];
    if (ch === "/" && next === "/") {
      const end = code.indexOf("\n", i);
      if (end < 0 || end >= caret) return { lexical: "comment", hash: null };
      i = end;
      continue;
    }
    if (ch === "/" && next === "*") {
      const end = code.indexOf("*/", i + 2);
      if (end < 0 || end + 2 > caret) return { lexical: "comment", hash: null };
      // Translation phase 3: a comment is one space, even across lines. It neither ends a
      // directive line nor starts a new line, so `hash` and `atLineStart` stay as they are.
      i = end + 2;
      continue;
    }
    if (ch === "#" && atLineStart) hash = i;
    atLineStart = false;
    if (ch === '"' || ch === "'") {
      let k = i + 1;
      while (k < code.length && code[k] !== ch && code[k] !== "\n") {
        if (code[k] === "\\" && k + 1 < code.length) k += code[k + 1] === "\r" && code[k + 2] === "\n" ? 2 : 1;
        k += 1;
      }
      if (k >= caret) return { lexical: ch === '"' ? "string" : "char", hash };
      i = code[k] === ch ? k + 1 : k;
      continue;
    }
    i += 1;
  }
  return { lexical: "code", hash };
}

function directiveAt(code: string, hash: number, caret: number): DirectiveContext {
  const head = code.slice(hash, caret);
  const name = /^#[ \t\f\v]*(\w*)$/.exec(head);
  if (name) return { kind: "name", prefix: name[1] ?? "" };
  const include = /^#[ \t\f\v]*include[ \t\f\v]*<([^>\n]*)$/.exec(head);
  if (!include) return { kind: "body" };
  const typed = include[1] ?? "";
  let start = typed.length;
  while (start > 0 && INCLUDE_PREFIX_CHAR.test(typed[start - 1] ?? "")) start -= 1;
  const lineEnd = code.indexOf("\n", caret);
  const rest = code.slice(caret, lineEnd < 0 ? code.length : lineEnd);
  return { kind: "include", prefix: typed.slice(start), closed: rest.includes(">") };
}

export function cursorContext(code: string, line: number, column: number): CursorContext {
  const caret = offsetOf(code, line, column);
  const { lexical, hash } = scan(code, caret);
  if (lexical !== "code" || hash === null) return { lexical, directive: null };
  return { lexical, directive: directiveAt(code, hash, caret) };
}
