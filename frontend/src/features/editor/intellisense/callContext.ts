/** The call surrounding the caret, found by a bracket-balanced backward scan over `lexC` tokens. */

import type { CToken } from "../../../lib/cLexer";
import { CLOSE, tokensBefore } from "./tokenScan";
import type { Pos } from "./types";

export interface ActiveCall {
  callee: string;
  /** 0-based index of the argument the caret is in. */
  argIndex: number;
  /** Position of the call's `(`. */
  open: Pos;
}

/** Keywords whose parenthesis is not a call. */
const NOT_CALLEES: ReadonlySet<string> = new Set(["if", "for", "while", "switch", "return", "sizeof", "_Alignof", "_Generic"]);
const MEMBER_OPS: ReadonlySet<string> = new Set([".", "->"]);

/**
 * Walks back from `at`: closers raise the depth; at depth 0 a `,` counts an argument, an
 * unmatched `(` after an identifier is the call (none when it follows `.` or `->`), a
 * grouping `(` or a `[` restarts the count one level out, and `;` or `{` ends the search.
 * Comments and literals never reach the scan.
 */
export function activeCall(tokens: readonly CToken[], at: Pos): ActiveCall | null {
  let depth = 0;
  let argIndex = 0;
  for (let k = tokensBefore(tokens, at) - 1; k >= 0; k -= 1) {
    const t = tokens[k];
    if (!t) break;
    const { text } = t;
    if (CLOSE.has(text)) {
      depth += 1;
      continue;
    }
    if (depth > 0) {
      if (text === "(" || text === "[" || text === "{") depth -= 1;
      continue;
    }
    if (text === ";" || text === "{") return null;
    if (text === ",") argIndex += 1;
    else if (text === "[") argIndex = 0;
    else if (text === "(") {
      const callee = tokens[k - 1];
      if (callee?.kind === "identifier") {
        // `ops->free(` calls a member, not the function or libc entry of that name.
        if (NOT_CALLEES.has(callee.text) || MEMBER_OPS.has(tokens[k - 2]?.text ?? "")) return null;
        return { callee: callee.text, argIndex, open: { line: t.line, column: t.column } };
      }
      argIndex = 0;
    }
  }
  return null;
}
