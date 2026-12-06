/**
 * The static C library catalog: the ISO C99/C11 headers plus the POSIX string and I/O
 * extensions glibc declares by default, with prototypes and one-line docs. Entries live in the
 * `libcData*` modules, one per header group; prototypes omit `restrict` for readability.
 */

import type { IncludeDirective } from "../../../lib/cDirectives";
import { parsePrototype } from "./declarations";
import { LIBC_CORE } from "./libcDataCore";
import { LIBC_IO } from "./libcDataIo";
import { LIBC_MATH } from "./libcDataMath";
import { LIBC_NUMERIC } from "./libcDataNumeric";
import { LIBC_STRING } from "./libcDataString";
import type { LibcSymbol } from "./libcEntry";
import type { FunctionDecl } from "./types";

export type { LibcKind, LibcSymbol } from "./libcEntry";

/** The headers `#include <` completes, in this order. */
export const LIBC_HEADERS: readonly string[] = [
  "stdio.h", "stdlib.h", "string.h", "stdbool.h", "stdint.h", "stddef.h", "limits.h",
  "math.h", "ctype.h", "assert.h", "errno.h", "time.h", "float.h", "inttypes.h", "stdarg.h", "strings.h",
];

export const LIBC_SYMBOLS: readonly LibcSymbol[] = [...LIBC_IO, ...LIBC_CORE, ...LIBC_STRING, ...LIBC_MATH, ...LIBC_NUMERIC];

const BY_NAME: ReadonlyMap<string, LibcSymbol> = new Map(LIBC_SYMBOLS.map((s) => [s.name, s]));
const SIGNATURES = new Map<string, FunctionDecl | null>();

export function libcSymbol(name: string): LibcSymbol | undefined {
  return BY_NAME.get(name);
}

/** The parsed prototype of a function or function-like macro, memoized; null for other symbols. */
export function libcSignature(symbol: LibcSymbol): FunctionDecl | null {
  if (symbol.prototype === null) return null;
  const cached = SIGNATURES.get(symbol.name);
  if (cached !== undefined) return cached;
  const parsed = parsePrototype(symbol.prototype);
  SIGNATURES.set(symbol.name, parsed);
  return parsed;
}

/** True when one of the symbol's headers is `#include <…>`d. */
export function isIncluded(symbol: LibcSymbol, includes: readonly IncludeDirective[]): boolean {
  return includes.some((i) => i.system && symbol.headers.includes(i.header));
}
