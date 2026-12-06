import { describe, expect, it } from "vitest";
import { BIT_MODES, canInspect, defaultBitMode, exactDecimal, floatBits, intBits } from "./bitView";

describe("bitView", () => {
  it("inspects finite numbers only", () => {
    expect(canInspect(42)).toBe(true);
    expect(canInspect(-0.5)).toBe(true);
    expect(canInspect("∞")).toBe(false);
    expect(canInspect("0x10")).toBe(false);
    expect(canInspect(Number.NaN)).toBe(false);
    expect(canInspect(Number.POSITIVE_INFINITY)).toBe(false);
  });

  it("offers every integer and IEEE 754 width", () => {
    expect(BIT_MODES.map((m) => `${m.kind}${String(m.bits)}`)).toEqual(["int8", "int16", "int32", "int64", "float32", "float64"]);
  });

  it("defaults by value shape", () => {
    expect(defaultBitMode(3)).toEqual({ kind: "int", bits: 32 });
    expect(defaultBitMode(-2)).toEqual({ kind: "int", bits: 32 });
    expect(defaultBitMode(4294967295)).toEqual({ kind: "int", bits: 32 });
    expect(defaultBitMode(-2147483649)).toEqual({ kind: "int", bits: 64 });
    expect(defaultBitMode(2 ** 40)).toEqual({ kind: "int", bits: 64 });
    expect(defaultBitMode(0.1)).toEqual({ kind: "float", bits: 64 });
  });

  it("decodes two's complement at every width", () => {
    expect(intBits(-2, 32)).toMatchObject({ hex: "0xFFFFFFFE", signed: "-2", unsigned: "4294967294", fits: true, exact: true });
    expect(intBits(-2, 64).hex).toBe("0xFFFFFFFFFFFFFFFE");
    expect(intBits(123, 8)).toMatchObject({ bits: "01111011", hex: "0x7B", fits: true });
    expect(intBits(200, 8)).toMatchObject({ signed: "-56", unsigned: "200", fits: true });
    expect(intBits(300, 8)).toMatchObject({ hex: "0x2C", fits: false });
    expect(intBits(-129, 8).fits).toBe(false);
    expect(intBits(2.5, 32).fits).toBe(false);
    expect(intBits(2 ** 64, 64).fits).toBe(false);
    expect(intBits(2 ** 60 + 1, 64).exact).toBe(false);
  });

  it("decodes IEEE 754 doubles and floats exactly", () => {
    expect(floatBits(0.1, 64)).toMatchObject({
      hex: "0x3FB999999999999A",
      sign: 0,
      exponent: -4,
      kind: "normal",
      stored: "0.1000000000000000055511151231257827021181583404541015625",
      changedByRounding: false,
    });
    expect(floatBits(0.100000001, 32)).toMatchObject({ hex: "0x3DCCCCCD", stored: "0.100000001490116119384765625", changedByRounding: true });
    expect(floatBits(-0, 64)).toMatchObject({ sign: 1, kind: "zero", exponent: null, stored: "-0" });
    expect(floatBits(5e-324, 64)).toMatchObject({ kind: "subnormal", exponent: -1022 });
    expect(floatBits(-2.5, 32)).toMatchObject({ hex: "0xC0200000", sign: 1, exponent: 1, exponentBits: "10000000", fractionBits: "01000000000000000000000" });
    expect(floatBits(1e39, 32)).toMatchObject({ kind: "infinity", stored: "Infinity", changedByRounding: true });
  });

  it("expands binary fractions exactly", () => {
    expect(exactDecimal(2.5)).toBe("2.5");
    expect(exactDecimal(-0.75)).toBe("-0.75");
    expect(exactDecimal(1e21)).toBe("1000000000000000000000");
    expect(exactDecimal(0)).toBe("0");
    expect(exactDecimal(-0)).toBe("-0");
  });
});
