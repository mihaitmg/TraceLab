import { describe, expect, it } from "vitest";
import { costs, functionCost, profileOf, profileResponse } from "../../test/profileFixtures";
import { accessMix, costBreakdown, effectiveMetric, isStartupFrame, meetsShare, metricValue, scopeCounts } from "./profileMetrics";
import { firstLines } from "./profileModel";

describe("profile metrics", () => {
  it("reads each metric from the costs", () => {
    const c = costs({ ir: 100, dr: 30, dw: 10, i1mr: 1, d1mr: 2, d1mw: 3, ilmr: 4, dlmr: 5, dlmw: 6 });
    expect([metricValue(c, "ir"), metricValue(c, "data"), metricValue(c, "l1"), metricValue(c, "ll")]).toEqual([100, 40, 6, 15]);
  });

  it("falls back to Ir when the cache was not simulated", () => {
    expect(effectiveMetric("l1", profileResponse("recursion"))).toBe("ir");
    expect(effectiveMetric("data", null)).toBe("ir");
    expect(effectiveMetric("l1", profileResponse("cache"))).toBe("l1");
    expect(effectiveMetric("ir", profileResponse("cache"))).toBe("ir");
  });

  it("recognises the start-up frames above main by their shape", () => {
    const totals = costs({ ir: 100 });
    expect(isStartupFrame(functionCost({ name: "(below main)", is_user: false }), totals)).toBe(true);
    expect(isStartupFrame(functionCost({ name: "__libc_start_call_main", is_user: false, inclusive_cost: costs({ ir: 100 }) }), totals)).toBe(true);
    expect(isStartupFrame(functionCost({ name: "printf", is_user: false, self_cost: costs({ ir: 5 }), inclusive_cost: costs({ ir: 100 }) }), totals)).toBe(false);
    expect(isStartupFrame(functionCost({ name: "main", inclusive_cost: costs({ ir: 100 }) }), totals)).toBe(false);
    const recursion = profileResponse("recursion");
    expect(recursion.functions.filter((fn) => isStartupFrame(fn, recursion.totals)).map((fn) => fn.name)).toEqual(["(below main)", "__libc_start_main@@GLIBC_2.34"]);
  });

  it("counts user and library functions without start-up frames", () => {
    const r = profileResponse("recursion");
    const counts = scopeCounts(r);
    expect(counts.user).toBe(r.functions.filter((fn) => fn.is_user).length);
    expect(counts.library).toBe(r.functions.length - counts.user - 2);
  });

  it("keeps a row whose self or trusted inclusive share reaches the minimum", () => {
    const row = { selfPercent: 0.2, inclusivePercent: 3 };
    expect(meetsShare(row, 0, true)).toBe(true);
    expect(meetsShare(row, 1, true)).toBe(true);
    expect(meetsShare(row, 1, false)).toBe(false);
    expect(meetsShare(row, 0.2, false)).toBe(true);
  });

  it("splits the metric into top functions, other user code and library", () => {
    const r = profileOf({
      totals: costs({ ir: 1000 }),
      user_self: costs({ ir: 700 }),
      functions: ["a", "b", "c"].map((name, i) => functionCost({ name, self_cost: costs({ ir: 300 - 100 * i }) })),
      lines: [],
    });
    const segments = costBreakdown(r, "ir", new Map([["a", 4]]), 2);
    expect(segments.map((s) => [s.label, s.value, s.percent, s.line])).toEqual([
      ["a", 300, 30, 4],
      ["b", 200, 20, null],
      ["Other user code", 200, 20, null],
      ["Library", 300, 30, null],
    ]);
    expect(costBreakdown(profileOf(), "ir", new Map())).toEqual([]);
    const recorded = profileResponse("recursion");
    const total = costBreakdown(recorded, "ir", firstLines(recorded)).reduce((sum, s) => sum + s.value, 0);
    expect(total).toBe(recorded.totals.ir);
  });

  it("splits simulated references into a mix and hit/miss proportions", () => {
    const mix = accessMix(costs({ ir: 60, dr: 30, dw: 10, i1mr: 2, d1mr: 6, d1mw: 2, ilmr: 1, dlmr: 2, dlmw: 1 }));
    expect(mix.references.map((p) => p.percent)).toEqual([60, 30, 10]);
    expect(mix.l1.map((p) => [p.label, p.value])).toEqual([
      ["L1 hits", 90],
      ["L1 misses", 10],
    ]);
    expect(mix.ll.map((p) => [p.label, p.percent])).toEqual([
      ["LL hits", 60],
      ["LL misses", 40],
    ]);
  });
});
