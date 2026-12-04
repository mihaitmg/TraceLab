import { describe, expect, it } from "vitest";
import { suggestTab } from "./suggestTab";

describe("suggestTab", () => {
  it("follows the only kind of data present", () => {
    expect(suggestTab(2, 0)).toBe("arrays");
    expect(suggestTab(0, 5)).toBe("graph");
  });

  it("does not decide when both or neither are present", () => {
    expect(suggestTab(1, 1)).toBeNull();
    expect(suggestTab(0, 0)).toBeNull();
  });
});
