import { describe, expect, it } from "vitest";
import { DEFAULT_SOURCE_NAME, singleSourceMapper } from "./sourceFiles";

describe("source files", () => {
  it("maps every recorded file of a single-source run onto the editor buffer", () => {
    const toBuffer = singleSourceMapper("prog.c");
    expect(toBuffer("/sandbox/work/target.c")).toBe("prog.c");
    expect(toBuffer("main.c")).toBe("prog.c");
    expect(DEFAULT_SOURCE_NAME).toMatch(/\.c$/);
  });
});
