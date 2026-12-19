import { describe, expect, it } from "vitest";
import { costs, functionCost, lineCost, profileOf, profileResponse } from "../../test/profileFixtures";
import type { Metric } from "./profileMetrics";
import { cpuHeat, formatPerCall, formatPercent, functionRows, hasLineCosts, hotLineRows, irPerCall, isPartial, missColumns, missRates, percentOf, type SortKey, summarize } from "./profileModel";
import { fallbackSort } from "./useSort";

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
    const names = (sort: SortKey, dir: "asc" | "desc", metric: Metric = "ir") => functionRows(r, { sort, dir, metric }).map((row) => row.name);
    expect(names("inclusive", "desc")).toEqual(["b", "a", "printf"]);
    expect(names("self", "desc")).toEqual(["a", "printf", "b"]);
    expect(names("calls", "asc")).toEqual(["printf", "b", "a"]);
    expect(names("name", "asc")).toEqual(["a", "b", "printf"]);
    expect(names("l1Misses", "desc")[0]).toBe("b");
    expect(names("llMisses", "desc")[0]).toBe("a");
    expect(names("perCall", "desc")).toEqual(["printf", "a", "b"]);
    // Self and inclusive follow the active metric.
    expect(names("self", "desc", "l1")[0]).toBe("b");
    expect(names("self", "desc", "ll")[0]).toBe("a");
  });

  it("averages self Ir per call", () => {
    expect(irPerCall(30, 7)).toBeCloseTo(4.2857);
    expect(irPerCall(30, 0)).toBeNull();
    expect([formatPerCall(4.2857), formatPerCall(5), formatPerCall(12345.6)]).toEqual(["4.3", "5", "12,346"]);
  });

  it("drops the miss column the active metric duplicates, and sorts by Self instead", () => {
    expect(missColumns(false, "ir")).toEqual({ l1: false, ll: false });
    expect(missColumns(true, "ir")).toEqual({ l1: true, ll: true });
    expect(missColumns(true, "data")).toEqual({ l1: true, ll: true });
    expect(missColumns(true, "l1")).toEqual({ l1: false, ll: true });
    expect(missColumns(true, "ll")).toEqual({ l1: true, ll: false });
    const columns = (metric: "l1" | "ll") => ({ ...missColumns(true, metric), callGraph: true });
    expect(fallbackSort({ key: "l1Misses", dir: "asc" }, columns("l1"))).toEqual({ key: "self", dir: "asc" });
    expect(fallbackSort({ key: "llMisses", dir: "desc" }, columns("ll"))).toEqual({ key: "self", dir: "desc" });
    expect(fallbackSort({ key: "llMisses", dir: "desc" }, columns("l1"))).toEqual({ key: "llMisses", dir: "desc" });
    expect(fallbackSort({ key: "calls", dir: "asc" }, columns("l1"))).toEqual({ key: "calls", dir: "asc" });
  });

  it.each(["calls", "perCall", "inclusive"] as const)("sorts by Self when an unreliable call graph hides %s", (key) => {
    const columns = { ...missColumns(true, "ir"), callGraph: false };
    expect(fallbackSort({ key, dir: "asc" }, columns)).toEqual({ key: "self", dir: "asc" });
    expect(fallbackSort({ key: "name", dir: "asc" }, columns)).toEqual({ key: "name", dir: "asc" });
  });

  it("computes shares in the active metric", () => {
    const r = profileResponse("cache");
    const [top] = functionRows(r, { sort: "self", dir: "desc", metric: "ll" }).filter((row) => row.isUser);
    expect(top!.name).toBe("by_cols");
    expect(top!.selfValue).toBe(top!.self.ilmr + top!.self.dlmr + top!.self.dlmw);
    expect(top!.selfPercent).toBeGreaterThan(50);
  });

  it("sinks the start-up frames above main to the bottom", () => {
    const rows = functionRows(profileResponse("recursion"), { sort: "inclusive", dir: "desc", metric: "ir" });
    expect(rows[0]!.name).toBe("main");
    const startup = rows.filter((row) => row.isStartup).map((row) => row.name);
    expect(startup).toEqual(expect.arrayContaining(["(below main)"]));
    expect(rows.slice(-startup.length).every((row) => row.isStartup)).toBe(true);
  });

  it("never shows a recursive function above 100 % and links user functions to their first line", () => {
    const r = profileResponse("recursion");
    const rows = functionRows(r, { sort: "inclusive", dir: "desc", metric: "ir" });
    expect(rows.every((row) => row.inclusivePercent <= 100 && row.selfPercent <= 100)).toBe(true);
    const fib = rows.find((row) => row.name === "fib")!;
    expect(fib.calls).toBe(21891);
    expect(fib.line).toBe(6); // the signature line: Callgrind charges the prologue to it
    expect(rows.find((row) => !row.isUser)?.line).toBeNull();
    expect(rows[0]!.inclusivePercent).toBe(100);
  });

  it("keeps the hottest lines first", () => {
    const r = profileResponse("cache");
    const lines = hotLineRows(r, { sort: "self", dir: "desc", metric: "ir" });
    expect(lines).toHaveLength(r.lines.length);
    expect(lines[0]!.self.ir).toBeGreaterThanOrEqual(lines[1]!.self.ir);
    expect(hotLineRows(r, { sort: "l1Misses", dir: "desc", metric: "ir" })[0]!.name).toBe("by_cols");
    expect(hotLineRows(r, { sort: "self", dir: "desc", metric: "l1" })[0]!.name).toBe("by_cols");
  });

  it("summarizes totals, the hot function and simulated miss rates only with a cache", () => {
    const cache = summarize(profileResponse("cache"));
    expect(cache.totalIr).toBe(117470745);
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

  it("draws CPU heat in the active metric, labelled simulated for cache metrics", () => {
    const r = profileOf({
      totals: costs({ ir: 1000, d1mr: 10 }),
      lines: [lineCost({ line: 3, self_cost: costs({ ir: 900 }) }), lineCost({ line: 7, self_cost: costs({ ir: 100, d1mr: 10 }) })],
    });
    const heat = cpuHeat(r, "target.c", identity, "l1");
    expect(heat.map((cell) => [cell.line, cell.level])).toEqual([[7, 5]]);
    expect(heat[0]!.tooltip).toBe("Line 7 · simulated 10 L1 misses (100% of all) in main");
  });
});
