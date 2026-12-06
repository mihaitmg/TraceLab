/**
 * Values of the variables a source line mentions, at the current stop, for the end of the
 * active line (`arr[j] = 43 · j = 2 · pivot = 19`). Only references the recording can answer
 * exactly are shown: locals, and array cells whose subscripts are plain names or numbers.
 */
import type { ArraySnapshot, Scalar } from "../../api/contracts";
import type { CToken } from "../../lib/cLexer";
import { classifyValue, shortAddress, truncate } from "../../lib/format";
import type { FrameScope } from "../../session/frames";

export interface InlineValue {
  line: number;
  text: string;
}

export interface ValueScope {
  locals: FrameScope["locals"];
  arrays: readonly ArraySnapshot[];
}

interface Reference {
  display: string;
  name: string;
  /** Subscript tokens (identifier or number), one per dimension; empty for a plain name. */
  indices: CToken[];
}

export function formatValue(value: Scalar | undefined): string {
  if (value === undefined) return "?";
  const kind = classifyValue(value);
  if (kind === "null") return "⏚ NULL";
  if (kind === "pointer") return `→ ${shortAddress(String(value))}`;
  return String(value);
}

const isIndexToken = (token: CToken | undefined): token is CToken => token?.kind === "identifier" || token?.kind === "number";

/** `[ idx ]` at `at`, or `null`. */
function subscriptAt(tokens: readonly CToken[], at: number): CToken | null {
  const index = tokens[at + 1];
  return tokens[at]?.text === "[" && isIndexToken(index) && tokens[at + 2]?.text === "]" ? index : null;
}

/** References in order of first appearance; members (`.x`, `->x`) are never names. */
function references(tokens: readonly CToken[]): Reference[] {
  const out: Reference[] = [];
  const seen = new Set<string>();
  const add = (ref: Reference) => {
    if (seen.has(ref.display)) return;
    seen.add(ref.display);
    out.push(ref);
  };
  tokens.forEach((token, i) => {
    if (token.kind !== "identifier") return;
    const previous = tokens[i - 1]?.text;
    if (previous === "." || previous === "->") return;
    if (tokens[i + 1]?.text !== "[") {
      add({ display: token.text, name: token.text, indices: [] });
      return;
    }
    // An array base: the cell is the reference, never the base pointer itself.
    const first = subscriptAt(tokens, i + 1);
    if (!first) return;
    const second = subscriptAt(tokens, i + 4);
    const indices = second ? [first, second] : [first];
    add({ display: `${token.text}${indices.map((t) => `[${t.text}]`).join("")}`, name: token.text, indices });
  });
  return out;
}

function indexValue(token: CToken, locals: ValueScope["locals"]): number | null {
  const value = token.kind === "number" ? Number(token.text) : locals[token.text];
  return typeof value === "number" && Number.isInteger(value) ? value : null;
}

function resolve(ref: Reference, scope: ValueScope): Scalar | undefined {
  if (ref.indices.length === 0) return scope.locals[ref.name];
  const array = scope.arrays.find((a) => a.name === ref.name);
  if (!array) return undefined;
  const [a, b] = ref.indices.map((token) => indexValue(token, scope.locals));
  if (a === null || a === undefined || a < 0) return undefined;
  if (ref.indices.length === 1) {
    if (array.kind !== "array") return undefined;
    const element = array.elements[a];
    return typeof element === "number" || typeof element === "string" ? element : undefined;
  }
  if (b === null || b === undefined || b < 0) return undefined;
  return array.rows?.[a]?.[b];
}

export function inlineValueText(lineTokens: readonly CToken[], scope: ValueScope, maxLength = 96): string | null {
  const parts: string[] = [];
  for (const ref of references(lineTokens)) {
    const value = resolve(ref, scope);
    if (value !== undefined) parts.push(`${ref.display} = ${formatValue(value)}`);
  }
  return parts.length === 0 ? null : truncate(parts.join(" · "), maxLength);
}
