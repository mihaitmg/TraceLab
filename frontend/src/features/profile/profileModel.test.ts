import { describe, expect, it } from "vitest";
import { costs, functionCost, lineCost, profileOf, profileResponse } from "../../test/profileFixtures";
import { cpuHeat, formatPercent, functionRows, hasLineCosts, hotLineRows, isPartial, missRates, percentOf, summarize } from "./profileModel";

const identity = (file: string) => file;

describe("profile model", () => {
  it("clamps percentages to [0, 100] and survives a zero total", () => {
    expect(percentOf(50, 200)).toBe(25);
    expect(percentOf(300, 200)).toBe(100);
    expect(percentOf(-1, 200)).toBe(0);
    expect(percentOf(5, 0)).toBe(0);
    expect([formatPercent(0), formatPercent(0.05), formatPercent(4.26), formatPercent(42.6)]).toEqual(["0%", "<0.1%", "4.3%", "43%"]);
  });

  it("computes miss rates per memory reference, zero-safe", () => {
    expect(missRates(costs())).toEqual({ l1: 0, ll: 0 });
    expect(missRates(costs({ ir: 60, dr: 30, dw: 10, i1mr: 1, d1mr: 3, d1mw: 1, ilmr: 1, dlmr: 1 }))).toEqual({ l1: 0.05, ll: 0.02 });
  });

  it("sorts function rows by every key, both ways", () => {
    const r = profileOf({
      totals: costs({ ir: 100 }),
      functions: [
        functionCost({ name: "b", calls: 3, self_cost: costs({ ir: 10, d1mr: 9 }), inclusive_cost: costs({ ir: 90 }) }),
        functionCost({ name: "a", calls: 7, self_cost: costs({ ir: 30, dlmr: 4 }), inclusive_cost: costs({ ir: 40 }) }),
        functionCost({ name: "printf", is_user: false, file: "", calls: 1, self_cost: costs({ ir: 20 }), inclusive_cost: costs({ ir: 20 }) }),
      ],
    });
    const names = (key: Parameters<typeof functionRows>[1], dir: "asc" | "desc") => functionRows(r, key, dir).map((row) => row.name);
    expect(names("inclusive", "desc")).toEqual(["b", "a", "printf"]);
    expect(names("self", "desc")).toEqual(["a", "printf", "b"]);
    expect(names("calls", "asc")).toEqual(["printf", "b", "a"]);
    expect(names("name", "asc")).toEqual(["a", "b", "printf"]);
    expect(names("l1Misses", "desc")[0]).toBe("b");
    expect(names("llMisses", "desc")[0]).toBe("a");
  });

  it("never shows a recursive function above 100 % and links user functions to their first line", () => {
    const r = profileResponse("recursion");
    const rows = functionRows(r, "inclusive", "desc");
    expect(rows.every((row) => row.inclusivePercent <= 100 && row.selfPercent <= 100)).toBe(true);
    const fib = rows.find((row) => row.name === "fib")!;
    expect(fib.calls).toBe(21891);
    expect(fib.line).toBe(6); // the signature line: Callgrind charges the prologue to it
    expect(rows.find((row) => !row.isUser)?.line).toBeNull();
    expect(rows[0]!.inclusivePercent).toBe(100);
  });

  it("keeps the hottest lines first, capped", () => {
    const r = profileResponse("cache");
    const lines = hotLineRows(r, "self", "desc", 3);
    expect(lines).toHaveLength(3);
    expect(lines[0]!.self.ir).toBeGreaterThanOrEqual(lines[1]!.self.ir);
    expect(hotLineRows(r, "l1Misses", "desc", 1)[0]!.name).toBe("by_cols");
  });

  it("summarizes totals, the hot function and simulated miss rates only with a cache", () => {
    const cache = summarize(profileResponse("cache"));
    expect(cache.totalIr).toBe(117471423);
    expect(["by_rows", "by_cols"]).toContain(cache.hot?.name);
    expect(cache.cache?.l1).toBeGreaterThan(0);
    expect(cache.partial).toBe(false);
    expect(summarize(profileResponse("recursion")).cache).toBeNull();
    const timeout = summarize(profileResponse("timeout"));
    expect(timeout.partial).toBe(true);
    expect(timeout.hot?.name).toBe("spin");
  });

  it("marks timeouts and cut dumps as partial", () => {
    expect(isPartial(profileResponse("timeout"))).toBe(true);
    expect(isPartial(profileOf({ complete: false }))).toBe(true);
    expect(isPartial(profileOf())).toBe(false);
    expect(hasLineCosts(profileResponse("timeout"))).toBe(true);
    expect(hasLineCosts(profileResponse("compile_error"))).toBe(false);
  });

  it("draws CPU heat only for user lines that cost something", () => {
    const r = profileOf({
      totals: costs({ ir: 1000 }),
      lines: [lineCost({ line: 3, self_cost: costs({ ir: 900 }) }), lineCost({ line: 4 }), lineCost({ line: 5, file: "other.c", self_cost: costs({ ir: 50 }) }), lineCost({ line: 6, self_cost: costs({ ir: 1 }) })],
    });
    const heat = cpuHeat(r, "target.c", identity);
    expect(heat.map((cell) => [cell.line, cell.level])).toEqual([
      [3, 5],
      [6, 1],
    ]);
    expect(heat[0]!.tooltip).toBe("Line 3 · 900 Ir (90% of all) in main");
    expect(cpuHeat(profileResponse("timeout"), "target.c", identity)[0]!.tooltip).toMatch(/partial profile$/);
  });
});
