import { describe, expect, it } from "vitest";
import { CALL_GRAPH_UNRELIABLE } from "../../profile/profileModel";
import { fnCost, profileResult } from "../testing/fixtures";
import { profileSection } from "./profileAnalytics";

const CODE = "#include <stdio.h>\nint work(int x) {\n    return x * 2;   \n}\nint main(void) {\n  return work(1);\n}\n";

describe("profileSection", () => {
  it("computes the simulated miss rates from the totals", () => {
    const section = profileSection(profileResult(), CODE);
    // ir 1000, dr 300, dw 100, i1mr 10, d1mr 20, d1mw 5, ilmr 2, dlmr 4, dlmw 1
    expect(section.cache?.rates.i1).toBeCloseTo(10 / 1000);
    expect(section.cache?.rates.d1).toBeCloseTo(25 / 400);
    expect(section.cache?.rates.ll).toBeCloseTo(7 / 1400);
    expect(section.cache?.rates.l1Combined).toBeCloseTo(35 / 1400);
    expect(section.cache?.readWriteRatio).toBe(3);
    expect(section.totals.dlmw).toBe(1);
  });

  it("describes the geometry the backend reported, never a built-in one", () => {
    const section = profileSection(profileResult(), CODE);
    expect(section.cache?.geometry.levels[0]?.size_bytes).toBe(32768);
    expect(section.cache?.geometryText).toContain("D1 48 KiB 12-way");
    expect(section.cache?.geometryText).toContain("LL 3 MiB");
  });

  it("states that there are no miss figures without a simulated cache", () => {
    const section = profileSection(profileResult({ cache: null }), CODE);
    expect(section.cache).toBeNull();
    expect(section.notices).toContain("Cache simulation was off: no miss figures.");
  });

  it("carries the unreliable call-graph notice", () => {
    const section = profileSection(profileResult({ call_graph_reliable: false }), CODE);
    expect(section.callGraphReliable).toBe(false);
    expect(section.notices).toContain(CALL_GRAPH_UNRELIABLE);
  });

  it("caps the main tables at the user's top 25 and keeps everything for the appendix", () => {
    const functions = Array.from({ length: 1200 }, (_, i) => fnCost(`f${String(i)}`, i + 1, { is_user: i % 2 === 0 }));
    const section = profileSection(profileResult({ functions }), CODE);
    expect(section.functions).toHaveLength(25);
    expect(section.functions.every((f) => f.isUser)).toBe(true);
    expect(section.functions[0]?.name).toBe("f1198");
    expect(section.allFunctions).toHaveLength(1200);
  });

  it("splits instructions between user and library code and names the hot function", () => {
    const section = profileSection(profileResult(), CODE);
    expect(section.userShare).toEqual({ user: 60, library: 40 });
    expect(section.hotFunction).toEqual({ name: "main", selfIr: 400, percent: 40 });
  });

  it("attaches the trimmed source line to each hot line", () => {
    const section = profileSection(profileResult(), CODE);
    expect(section.hotLines.find((l) => l.line === 3)?.snippet).toBe("return x * 2;");
    expect(section.hotLines[0]?.line).toBe(6);
  });

  it("flags a partial profile", () => {
    const section = profileSection(profileResult({ status: "timeout" }), CODE);
    expect(section.partial).toBeTruthy();
    expect(section.notices.some((n) => /partial/i.test(n))).toBe(true);
  });
});
