/**
 * Bit-level views of a recorded number: two's complement at every integer width and the
 * IEEE 754 single / double layout. The recording carries values, not C types, so a number
 * is decoded under the width the user picks; integral doubles arrive as integers and
 * integers beyond 2^53 arrive already rounded, which `IntBits.exact` and `fits` expose.
 * Decimal expansions are exact (a binary fraction always has a finite decimal form).
 */

export type BitMode = { kind: "int"; bits: 8 | 16 | 32 | 64 } | { kind: "float"; bits: 32 | 64 };

export const BIT_MODES: readonly BitMode[] = [
  { kind: "int", bits: 8 },
  { kind: "int", bits: 16 },
  { kind: "int", bits: 32 },
  { kind: "int", bits: 64 },
  { kind: "float", bits: 32 },
  { kind: "float", bits: 64 },
];

/** Only finite JS numbers have bits to show: `"∞"` sentinels, pointers and text do not. */
export function canInspect(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

const INT32_MIN = -(2 ** 31);
const UINT32_MAX = 2 ** 32 - 1;

/** int32 for an integer that fits int32 or uint32, int64 for a wider one, float64 otherwise. */
export function defaultBitMode(value: number): BitMode {
  if (!Number.isInteger(value)) return { kind: "float", bits: 64 };
  return value >= INT32_MIN && value <= UINT32_MAX ? { kind: "int", bits: 32 } : { kind: "int", bits: 64 };
}

export interface IntBits {
  bits: string;
  hex: string;
  signed: string;
  unsigned: string;
  /** Integral and inside [−2^(bits−1), 2^bits − 1]: the pattern is the value, not a wrap. */
  fits: boolean;
  /** A safe integer: the recorded digits are the C value, not a rounded double. */
  exact: boolean;
}

export function intBits(value: number, bits: 8 | 16 | 32 | 64): IntBits {
  const whole = BigInt(Math.trunc(value));
  const unsigned = BigInt.asUintN(bits, whole);
  const width = BigInt(bits);
  const fits = Number.isInteger(value) && whole >= -(1n << (width - 1n)) && whole <= (1n << width) - 1n;
  return {
    bits: unsigned.toString(2).padStart(bits, "0"),
    hex: hexOf(unsigned, bits),
    signed: BigInt.asIntN(bits, whole).toString(),
    unsigned: unsigned.toString(),
    fits,
    exact: Number.isSafeInteger(value),
  };
}

export interface FloatBits {
  bits: string;
  hex: string;
  sign: 0 | 1;
  exponentBits: string;
  fractionBits: string;
  /** Unbiased exponent; `null` for zero, infinity and NaN. */
  exponent: number | null;
  kind: "zero" | "subnormal" | "normal" | "infinity" | "nan";
  /** The exact decimal value of the stored pattern. */
  stored: string;
  /** Storing the value at this width changed it (always false for float64). */
  changedByRounding: boolean;
}

const FLOAT_LAYOUT = {
  32: { exponent: 8, bias: 127 },
  64: { exponent: 11, bias: 1023 },
} as const;

export function floatBits(value: number, bits: 32 | 64): FloatBits {
  const view = new DataView(new ArrayBuffer(8));
  let storedValue: number;
  let pattern: bigint;
  if (bits === 32) {
    storedValue = Math.fround(value);
    view.setFloat32(0, storedValue);
    pattern = BigInt(view.getUint32(0));
  } else {
    storedValue = value;
    view.setFloat64(0, storedValue);
    pattern = view.getBigUint64(0);
  }
  const layout = FLOAT_LAYOUT[bits];
  const binary = pattern.toString(2).padStart(bits, "0");
  const exponentBits = binary.slice(1, 1 + layout.exponent);
  const fractionBits = binary.slice(1 + layout.exponent);
  const biased = Number.parseInt(exponentBits, 2);
  const fractionZero = !fractionBits.includes("1");
  const kind: FloatBits["kind"] =
    biased === 0 ? (fractionZero ? "zero" : "subnormal") : biased === 2 ** layout.exponent - 1 ? (fractionZero ? "infinity" : "nan") : "normal";
  const exponent = kind === "normal" ? biased - layout.bias : kind === "subnormal" ? 1 - layout.bias : null;
  return {
    bits: binary,
    hex: hexOf(pattern, bits),
    sign: binary.startsWith("1") ? 1 : 0,
    exponentBits,
    fractionBits,
    exponent,
    kind,
    stored: exactDecimal(storedValue),
    changedByRounding: !Object.is(storedValue, value),
  };
}

/** The exact decimal expansion of a double: |x| = M·2^E printed without rounding. */
export function exactDecimal(value: number): string {
  if (!Number.isFinite(value)) return String(value);
  const sign = value < 0 || Object.is(value, -0) ? "-" : "";
  const view = new DataView(new ArrayBuffer(8));
  view.setFloat64(0, Math.abs(value));
  const raw = view.getBigUint64(0);
  const biased = Number(raw >> 52n);
  const fraction = raw & ((1n << 52n) - 1n);
  let mantissa = biased === 0 ? fraction : fraction | (1n << 52n);
  let exponent = biased === 0 ? -1074 : biased - 1075;
  if (mantissa === 0n) return `${sign}0`;
  while (exponent < 0 && (mantissa & 1n) === 0n) {
    mantissa >>= 1n;
    exponent += 1;
  }
  if (exponent >= 0) return sign + (mantissa << BigInt(exponent)).toString();
  const places = -exponent;
  const digits = (mantissa * 5n ** BigInt(places)).toString().padStart(places + 1, "0");
  const whole = digits.slice(0, digits.length - places);
  const decimals = digits.slice(digits.length - places).replace(/0+$/, "");
  return decimals === "" ? sign + whole : `${sign}${whole}.${decimals}`;
}

function hexOf(pattern: bigint, bits: number): string {
  return `0x${pattern.toString(16).toUpperCase().padStart(bits / 4, "0")}`;
}
