/**
 * The shape of a libc catalog entry and the constructors the `libcData*` modules build entries
 * with. No imports: the data modules depend on this file alone.
 */

export type LibcKind = "function" | "type" | "constant" | "macro";

export interface LibcSymbol {
  name: string;
  headers: readonly string[];
  kind: LibcKind;
  /** C prototype for functions and function-like macros; null otherwise. */
  prototype: string | null;
  doc: string;
}

const PROTOTYPE_NAME = /(\w+)\s*\(/;

/** A function: `headers` space-separated, the name read from the prototype. */
export const fn = (headers: string, prototype: string, doc: string): LibcSymbol => ({
  name: PROTOTYPE_NAME.exec(prototype)?.[1] ?? prototype,
  headers: headers.split(" "),
  kind: "function",
  prototype,
  doc,
});

const sym = (kind: Exclude<LibcKind, "function">, headers: string, name: string, doc: string, prototype: string | null = null): LibcSymbol => ({
  name,
  headers: headers.split(" "),
  kind,
  prototype,
  doc,
});

export const type = (headers: string, name: string, doc: string): LibcSymbol => sym("type", headers, name, doc);
export const constant = (headers: string, name: string, doc: string): LibcSymbol => sym("constant", headers, name, doc);
/** A macro; function-like macros carry a C prototype for signature help. */
export const macro = (headers: string, name: string, doc: string, prototype: string | null = null): LibcSymbol =>
  sym("macro", headers, name, doc, prototype);

/** The ISO C headers that each define `NULL` and `size_t`. */
export const COMMON = "stddef.h stdio.h stdlib.h string.h time.h";
/** `<inttypes.h>` includes `<stdint.h>`, so either include provides the `<stdint.h>` names. */
export const STDINT = "stdint.h inttypes.h";
/** The widths of the exact, least and fast fixed-width integer types. */
export const INT_WIDTHS = [8, 16, 32, 64] as const;
