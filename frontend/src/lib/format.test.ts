import { describe, expect, it } from "vitest";
import { sourcePlace } from "./format";

describe("sourcePlace", () => {
  it("names the line and its function", () => {
    expect(sourcePlace(12, "make")).toBe("line 12 in make()");
  });

  it("leaves out an unknown function instead of printing empty parentheses", () => {
    expect(sourcePlace(12, "")).toBe("line 12");
  });

  it("says when the line is outside the user's code", () => {
    expect(sourcePlace(0, "malloc")).toBe("an unknown line");
  });
});
