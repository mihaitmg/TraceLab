/** Display helpers for raw C values as they arrive from GDB. */

const NULL_TOKENS = new Set(["NULL", "null", "(nil)", "0x0", "0X0"]);
const HEX_ADDRESS = /^0x[0-9a-f]+$/i;

export type ValueKind = "null" | "pointer" | "infinity" | "number" | "char" | "string" | "summary" | "text";

export function classifyValue(value: unknown): ValueKind {
  if (typeof value === "number") return "number";
  const text = String(value).trim();
  if (NULL_TOKENS.has(text) || /^0x0+$/i.test(text)) return "null";
  if (HEX_ADDRESS.test(text)) return "pointer";
  if (text === "∞" || text === "-∞") return "infinity";
  if (/^-?\d+(\.\d+)?(e[+-]?\d+)?$/i.test(text)) return "number";
  if (/^-?\d+ '.*'$/.test(text) || /^'.*'$/.test(text)) return "char";
  if (text.startsWith('"')) return "string";
  if (/^ptr\[\d+\]/.test(text) || text.startsWith("{") || text.startsWith("[")) return "summary";
  return "text";
}

export function shortAddress(address: string, keep = 6): string {
  const text = address.trim();
  if (!HEX_ADDRESS.test(text) || text.length <= keep + 4) return text;
  return `0x…${text.slice(-keep)}`;
}

/**
 * ``line 12 in make()`` (``line 12`` when the function is unknown), or ``an unknown
 * line`` for a site outside the user's code (line 0).
 */
export function sourcePlace(line: number, func: string): string {
  if (line <= 0) return "an unknown line";
  return func ? `line ${String(line)} in ${func}()` : `line ${String(line)}`;
}

export function truncate(text: string, max: number): string {
  return text.length > max ? `${text.slice(0, Math.max(1, max - 1))}…` : text;
}

/** Stable, well-spread hue for a variable name (badge colours). */
export function hashName(name: string): number {
  let hash = 0;
  for (let i = 0; i < name.length; i++) hash = (hash * 31 + name.charCodeAt(i)) >>> 0;
  return hash;
}
