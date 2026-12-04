/**
 * Struct card rows from a heap node's `fields`.
 *
 * Values arrive as GDB renders them, so a nested struct (`{x = 1, c = 123 '{'}`) or a
 * string (`"a, b"`) can hold commas and braces that are not separators. Splitting is
 * quote-aware and bracket-balanced so a char literal like `'{'` or `','` never breaks
 * a field apart.
 */
import { classifyValue, type ValueKind } from "../../lib/format";

export interface FieldRow {
  key: string;
  value: string;
  kind: ValueKind;
}

/** Split on top-level commas, ignoring commas inside quotes, braces, brackets and parens. */
export function splitTopLevel(text: string): string[] {
  const tokens: string[] = [];
  let depth = 0;
  let quote: "'" | '"' | null = null;
  let start = 0;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (quote) {
      if (ch === "\\") i++;
      else if (ch === quote) quote = null;
      continue;
    }
    if (ch === "'" || ch === '"') quote = ch;
    else if (ch === "{" || ch === "[" || ch === "(") depth++;
    else if (ch === "}" || ch === "]" || ch === ")") depth = Math.max(0, depth - 1);
    else if (ch === "," && depth === 0) {
      const piece = text.slice(start, i).trim();
      if (piece) tokens.push(piece);
      start = i + 1;
    }
  }
  const tail = text.slice(start).trim();
  if (tail) tokens.push(tail);
  return tokens;
}

const ASSIGNMENT = /^([A-Za-z_]\w*)\s*=\s*([\s\S]+)$/;

/** `{a = 1, b = 2}` as `[["a", "1"], ["b", "2"]]`, or `null` if it is not a struct body. */
export function structMembers(text: string): [string, string][] | null {
  const trimmed = text.trim();
  if (!trimmed.startsWith("{") || !trimmed.endsWith("}")) return null;
  const members: [string, string][] = [];
  for (const token of splitTopLevel(trimmed.slice(1, -1))) {
    const match = ASSIGNMENT.exec(token);
    if (!match?.[1] || match[2] === undefined) return null;
    members.push([match[1], match[2].trim()]);
  }
  return members.length > 0 ? members : null;
}

function stringify(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(stringify).join(", ")}]`;
  if (typeof value === "string") return value.trim();
  if (typeof value === "number" || typeof value === "boolean" || typeof value === "bigint") return String(value);
  if (value === null || value === undefined) return "";
  return JSON.stringify(value);
}

/**
 * One row per field, in the backend's (declaration) order. A nested struct value is
 * expanded one level into `outer.member` rows; anything else stays a single row.
 */
export function fieldRows(fields: Readonly<Record<string, unknown>>): FieldRow[] {
  const rows: FieldRow[] = [];
  const push = (key: string, value: string) => {
    rows.push({ key, value, kind: classifyValue(value) });
  };
  for (const [key, raw] of Object.entries(fields)) {
    const value = stringify(raw);
    const members = structMembers(value);
    if (members) for (const [member, inner] of members) push(`${key}.${member}`, inner);
    else push(key, value);
  }
  return rows;
}
