import { describe, expect, it } from "vitest";
import { fieldRows, splitTopLevel, structMembers } from "./fieldRows";

describe("splitTopLevel", () => {
  it("splits on top-level commas only", () => {
    expect(splitTopLevel("a = 1, b = {2, 3}, c = [4, 5], d = f(6, 7)")).toEqual(["a = 1", "b = {2, 3}", "c = [4, 5]", "d = f(6, 7)"]);
  });

  it("never splits inside char literals that hold separators or braces", () => {
    expect(splitTopLevel("open = 123 '{', comma = 44 ',', close = 125 '}'")).toEqual(["open = 123 '{'", "comma = 44 ','", "close = 125 '}'"]);
  });

  it("respects strings and escaped quotes", () => {
    expect(splitTopLevel(String.raw`name = "a, \"b\", {c}", q = 39 '\''`)).toEqual([String.raw`name = "a, \"b\", {c}"`, String.raw`q = 39 '\''`]);
  });

  it("drops empty pieces", () => {
    expect(splitTopLevel(" , a ,, b, ")).toEqual(["a", "b"]);
  });
});

describe("structMembers", () => {
  it("reads a GDB struct body", () => {
    expect(structMembers("{x = 1, tag = 123 '{'}")).toEqual([["x", "1"], ["tag", "123 '{'"]]);
  });

  it("rejects values that are not struct bodies", () => {
    expect(structMembers("{1, 2, 3}")).toBeNull();
    expect(structMembers("42")).toBeNull();
    expect(structMembers("{}")).toBeNull();
  });
});

describe("fieldRows", () => {
  it("keeps declaration order and classifies every value", () => {
    const rows = fieldRows({ key: 10, left: "0x4050f0", right: "NULL", adj: "ptr[5] (4 active)", tag: "97 'a'" });
    expect(rows.map((r) => [r.key, r.value, r.kind])).toEqual([
      ["key", "10", "number"],
      ["left", "0x4050f0", "pointer"],
      ["right", "NULL", "null"],
      ["adj", "ptr[5] (4 active)", "summary"],
      ["tag", "97 'a'", "char"],
    ]);
  });

  it("expands a nested struct one level into dotted rows", () => {
    const rows = fieldRows({ pos: "{x = 3, sym = 44 ','}", id: 1 });
    expect(rows.map((r) => r.key)).toEqual(["pos.x", "pos.sym", "id"]);
    expect(rows[1]?.value).toBe("44 ','");
  });

  it("renders arrays and missing values without throwing", () => {
    expect(fieldRows({ vals: [1, 2, 3], gone: null }).map((r) => r.value)).toEqual(["[1, 2, 3]", ""]);
  });
});
