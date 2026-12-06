/**
 * `<stdint.h>`, `<inttypes.h>`, `<limits.h>` and `<float.h>`. The regular families (fixed-width
 * types and limits, `PRI*` / `SCN*` conversions, `FLT_*` / `DBL_*` / `LDBL_*` characteristics)
 * are generated from tables. Every `<stdint.h>` name also lists `<inttypes.h>`, which includes it.
 */

import { constant, fn, INT_WIDTHS, type LibcSymbol, macro, STDINT, type } from "./libcEntry";

const I = "inttypes.h";
const F = "float.h";

const fixedWidth: LibcSymbol[] = INT_WIDTHS.flatMap((n) => [
  type(STDINT, `int${n}_t`, `Signed integer of exactly ${n} bits.`),
  type(STDINT, `uint${n}_t`, `Unsigned integer of exactly ${n} bits.`),
  type(STDINT, `int_least${n}_t`, `Smallest signed integer type with at least ${n} bits.`),
  type(STDINT, `uint_least${n}_t`, `Smallest unsigned integer type with at least ${n} bits.`),
  type(STDINT, `int_fast${n}_t`, `Fastest signed integer type with at least ${n} bits.`),
  type(STDINT, `uint_fast${n}_t`, `Fastest unsigned integer type with at least ${n} bits.`),
  constant(STDINT, `INT${n}_MIN`, `Minimum value of int${n}_t.`),
  constant(STDINT, `INT${n}_MAX`, `Maximum value of int${n}_t.`),
  constant(STDINT, `UINT${n}_MAX`, `Maximum value of uint${n}_t.`),
  macro(STDINT, `INT${n}_C`, `Integer constant of type int_least${n}_t, e.g. INT${n}_C(42).`, `int_least${n}_t INT${n}_C(value)`),
  macro(STDINT, `UINT${n}_C`, `Integer constant of type uint_least${n}_t, e.g. UINT${n}_C(42).`, `uint_least${n}_t UINT${n}_C(value)`),
]);

/** `PRI` / `SCN` conversion letters: what each prints and scans (null: no `SCN` form), and signedness. */
const CONVERSIONS = [
  { letter: "d", print: "decimal", scan: "decimal", signed: true },
  { letter: "i", print: "decimal", scan: "prefix-detected base", signed: true },
  { letter: "o", print: "octal", scan: "octal", signed: false },
  { letter: "u", print: "decimal", scan: "decimal", signed: false },
  { letter: "x", print: "hexadecimal", scan: "hexadecimal", signed: false },
  { letter: "X", print: "uppercase hexadecimal", scan: null, signed: false },
] as const;
const SUFFIXES = [...INT_WIDTHS.map(String), "MAX", "PTR"] as const;
const typeFor = (suffix: string, signed: boolean): string => {
  const base = suffix === "MAX" ? "intmax_t" : suffix === "PTR" ? "intptr_t" : `int${suffix}_t`;
  return signed ? base : `u${base}`;
};

const formatMacros: LibcSymbol[] = CONVERSIONS.flatMap(({ letter, print, scan, signed }) =>
  SUFFIXES.flatMap((suffix) => {
    const target = typeFor(suffix, signed);
    const pri = `PRI${letter}${suffix}`;
    const scn = `SCN${letter}${suffix}`;
    return [
      constant(I, pri, `printf ${print} conversion for ${target}, e.g. "%" ${pri}.`),
      ...(scan === null ? [] : [constant(I, scn, `scanf ${scan} conversion for ${target}, e.g. "%" ${scn}.`)]),
    ];
  }),
);

const FLOATING = [
  { prefix: "FLT", name: "float" },
  { prefix: "DBL", name: "double" },
  { prefix: "LDBL", name: "long double" },
] as const;

const floating: LibcSymbol[] = FLOATING.flatMap(({ prefix, name }) => [
  constant(F, `${prefix}_MAX`, `Maximum finite ${name}.`),
  constant(F, `${prefix}_MIN`, `Minimum normalized positive ${name}.`),
  constant(F, `${prefix}_TRUE_MIN`, `Minimum positive ${name}, subnormals included.`),
  constant(F, `${prefix}_EPSILON`, `Difference between 1 and the next larger ${name}.`),
  constant(F, `${prefix}_DIG`, `Decimal digits that survive a text → ${name} → text round trip.`),
  constant(F, `${prefix}_DECIMAL_DIG`, `Decimal digits needed for any ${name} to survive a round trip through text.`),
  constant(F, `${prefix}_MANT_DIG`, `Number of base-FLT_RADIX digits in the ${name} significand.`),
  constant(F, `${prefix}_MIN_EXP`, `Minimum e such that FLT_RADIX^(e-1) is a normalized ${name}.`),
  constant(F, `${prefix}_MAX_EXP`, `Maximum e such that FLT_RADIX^(e-1) is a finite ${name}.`),
  constant(F, `${prefix}_MIN_10_EXP`, `Minimum e such that 10^e is a normalized ${name}.`),
  constant(F, `${prefix}_MAX_10_EXP`, `Maximum e such that 10^e is a finite ${name}.`),
]);

export const LIBC_NUMERIC: readonly LibcSymbol[] = [
  // <stdint.h>
  ...fixedWidth,
  type(STDINT, "intptr_t", "Signed integer able to hold a converted void pointer."),
  type(STDINT, "uintptr_t", "Unsigned integer able to hold a converted void pointer."),
  type(STDINT, "intmax_t", "Widest signed integer type."),
  type(STDINT, "uintmax_t", "Widest unsigned integer type."),
  constant(STDINT, "INTPTR_MIN", "Minimum value of intptr_t."),
  constant(STDINT, "INTPTR_MAX", "Maximum value of intptr_t."),
  constant(STDINT, "UINTPTR_MAX", "Maximum value of uintptr_t."),
  constant(STDINT, "INTMAX_MIN", "Minimum value of intmax_t."),
  constant(STDINT, "INTMAX_MAX", "Maximum value of intmax_t."),
  constant(STDINT, "UINTMAX_MAX", "Maximum value of uintmax_t."),
  constant(STDINT, "PTRDIFF_MIN", "Minimum value of ptrdiff_t."),
  constant(STDINT, "PTRDIFF_MAX", "Maximum value of ptrdiff_t."),
  constant(STDINT, "SIZE_MAX", "Maximum value of size_t."),
  macro(STDINT, "INTMAX_C", "Integer constant of type intmax_t, e.g. INTMAX_C(42).", "intmax_t INTMAX_C(value)"),
  macro(STDINT, "UINTMAX_C", "Integer constant of type uintmax_t, e.g. UINTMAX_C(42).", "uintmax_t UINTMAX_C(value)"),
  // <inttypes.h>
  type(I, "imaxdiv_t", "Result of imaxdiv: intmax_t members quot and rem."),
  fn(I, "intmax_t imaxabs(intmax_t j)", "Absolute value of an intmax_t."),
  fn(I, "imaxdiv_t imaxdiv(intmax_t numer, intmax_t denom)", "Quotient and remainder of two intmax_t values in one call."),
  fn(I, "intmax_t strtoimax(const char *str, char **endptr, int base)", "Converts a string to intmax_t in the given base, reporting the end."),
  fn(I, "uintmax_t strtoumax(const char *str, char **endptr, int base)", "Converts a string to uintmax_t in the given base, reporting the end."),
  ...formatMacros,
  // <limits.h>
  constant("limits.h", "CHAR_BIT", "Number of bits in a char."),
  constant("limits.h", "SCHAR_MIN", "Minimum value of signed char."),
  constant("limits.h", "SCHAR_MAX", "Maximum value of signed char."),
  constant("limits.h", "UCHAR_MAX", "Maximum value of unsigned char."),
  constant("limits.h", "CHAR_MIN", "Minimum value of char."),
  constant("limits.h", "CHAR_MAX", "Maximum value of char."),
  constant("limits.h", "MB_LEN_MAX", "Maximum number of bytes in a multibyte character."),
  constant("limits.h", "SHRT_MIN", "Minimum value of short."),
  constant("limits.h", "SHRT_MAX", "Maximum value of short."),
  constant("limits.h", "USHRT_MAX", "Maximum value of unsigned short."),
  constant("limits.h", "INT_MIN", "Minimum value of int."),
  constant("limits.h", "INT_MAX", "Maximum value of int."),
  constant("limits.h", "UINT_MAX", "Maximum value of unsigned int."),
  constant("limits.h", "LONG_MIN", "Minimum value of long."),
  constant("limits.h", "LONG_MAX", "Maximum value of long."),
  constant("limits.h", "ULONG_MAX", "Maximum value of unsigned long."),
  constant("limits.h", "LLONG_MIN", "Minimum value of long long."),
  constant("limits.h", "LLONG_MAX", "Maximum value of long long."),
  constant("limits.h", "ULLONG_MAX", "Maximum value of unsigned long long."),
  // <float.h>
  constant(F, "FLT_RADIX", "Radix of the floating-point exponent: 2 on IEEE 754."),
  constant(F, "FLT_ROUNDS", "Current rounding mode: 1 means to nearest."),
  constant(F, "FLT_EVAL_METHOD", "How floating expressions are evaluated: 0 means in their own type."),
  constant(F, "DECIMAL_DIG", "Decimal digits needed for the widest floating type to survive a round trip through text."),
  ...floating,
];
