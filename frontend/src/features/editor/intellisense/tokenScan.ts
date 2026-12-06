/** Iterative bracket-aware scans over the `lexC` token stream, shared by the C parsers. */

import type { CToken } from "../../../lib/cLexer";

export type Tokens = readonly CToken[];

export const OPEN: ReadonlySet<string> = new Set(["(", "[", "{"]);
export const CLOSE: ReadonlySet<string> = new Set([")", "]", "}"]);

/** Source-like text of tokens[from, to): one space wherever the source had whitespace. */
export function tokensText(tokens: Tokens, from: number, to: number): string {
  let out = "";
  for (let k = from; k < to; k += 1) {
    const t = tokens[k];
    if (!t) break;
    const prev = tokens[k - 1];
    if (k > from && prev && (prev.line !== t.line || prev.column + prev.text.length < t.column)) out += " ";
    out += t.text;
  }
  return out;
}

/**
 * Scans the `(` or `[` group opened at `open`. `;`, `{` and `}` never occur inside a declarator
 * group, so they stop the scan early: `close` is then null and `end` is the stopping index.
 */
export function scanGroup(tokens: Tokens, open: number): { close: number | null; end: number } {
  let depth = 0;
  for (let k = open; k < tokens.length; k += 1) {
    const text = tokens[k]?.text ?? "";
    if (text === ";" || text === "{" || text === "}") return { close: null, end: k };
    if (OPEN.has(text)) depth += 1;
    else if (CLOSE.has(text)) {
      depth -= 1;
      if (depth === 0) return { close: k, end: k + 1 };
    }
  }
  return { close: null, end: tokens.length };
}

/** Index of the `,`, `;` or unmatched closer that ends an initializer or bit-field width. */
export function skipInitializer(tokens: Tokens, from: number): number {
  let depth = 0;
  for (let k = from; k < tokens.length; k += 1) {
    const text = tokens[k]?.text ?? "";
    if (text === ";") return k;
    if (OPEN.has(text)) depth += 1;
    else if (CLOSE.has(text)) {
      if (depth === 0) return k;
      depth -= 1;
    } else if (text === "," && depth === 0) return k;
  }
  return tokens.length;
}

/** Index after the statement at `from`: past its `;`, or at an unmatched `}`; always > from. */
export function skipStatement(tokens: Tokens, from: number): number {
  let depth = 0;
  for (let k = from; k < tokens.length; k += 1) {
    const text = tokens[k]?.text ?? "";
    if (text === ";") return k + 1;
    if (OPEN.has(text)) depth += 1;
    else if (CLOSE.has(text)) {
      if (depth === 0) return k === from ? k + 1 : k;
      depth -= 1;
    }
  }
  return tokens.length;
}

/** Index after the `}` matching the `{` at `open`, counting braces only. */
export function skipBraces(tokens: Tokens, open: number): number {
  let depth = 0;
  for (let k = open; k < tokens.length; k += 1) {
    const text = tokens[k]?.text;
    if (text === "{") depth += 1;
    else if (text === "}" && --depth === 0) return k + 1;
  }
  return tokens.length;
}

/** Index after the last token that starts before `at` (tokens are in source order). */
export function tokensBefore(tokens: Tokens, at: Pick<CToken, "line" | "column">): number {
  let lo = 0;
  let hi = tokens.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    const t = tokens[mid];
    if (t && (t.line < at.line || (t.line === at.line && t.column < at.column))) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}
