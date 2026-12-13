/**
 * The cost a profile view ranks by (the active metric) and the row filters of the
 * report: scope (your code or everything), the minimum share, and the synthetic
 * start-up frames that sit above `main`.
 */
import type { FunctionCost, ProfileCosts, ProfileResponse } from "../../api/contracts";
import type { Metric } from "../../session/profileViewStore";

export type { Metric, Scope } from "../../session/profileViewStore";

export interface MetricInfo {
  id: Metric;
  /** Selector label. */
  label: string;
  /** Unit after a count: `1,234 Ir`, `56 L1 misses`. */
  unit: string;
  /** Counted only when the cache was simulated. */
  needsCache: boolean;
}

const IR: MetricInfo = { id: "ir", label: "Instructions (Ir)", unit: "Ir", needsCache: false };

export const METRICS: readonly MetricInfo[] = [
  IR,
  { id: "data", label: "Data accesses (Dr+Dw)", unit: "data accesses", needsCache: true },
  { id: "l1", label: "L1 misses", unit: "L1 misses", needsCache: true },
  { id: "ll", label: "LL misses", unit: "LL misses", needsCache: true },
];

export function metricInfo(metric: Metric): MetricInfo {
  return METRICS.find((m) => m.id === metric) ?? IR;
}

export function metricValue(c: ProfileCosts, metric: Metric): number {
  switch (metric) {
    case "ir":
      return c.ir;
    case "data":
      return c.dr + c.dw;
    case "l1":
      return c.i1mr + c.d1mr + c.d1mw;
    case "ll":
      return c.ilmr + c.dlmr + c.dlmw;
  }
}

/** `metric` when `r` counted it, else `Ir` (a cache metric on an `Ir`-only run). */
export function effectiveMetric(metric: Metric, r: ProfileResponse | null): Metric {
  return metricInfo(metric).needsCache && r?.cache == null ? "ir" : metric;
}

export const MIN_SHARE_MAX = 5;
export const MIN_SHARE_STEP = 0.5;

/** Valgrind's name for the frames between the process entry point and `main`. */
const BELOW_MAIN = "(below main)";

/**
 * A synthetic start-up frame: library code that runs nothing of its own while `main` is
 * collected and only calls into it, so it always reads 0% self and ~100% inclusive.
 * Recognised by that shape, plus Valgrind's own `(below main)` label.
 */
export function isStartupFrame(fn: FunctionCost, totals: ProfileCosts): boolean {
  if (fn.is_user) return false;
  if (fn.name === BELOW_MAIN) return true;
  return fn.self_cost.ir === 0 && totals.ir > 0 && fn.inclusive_cost.ir >= totals.ir;
}

export interface ScopeCounts {
  user: number;
  /** Library functions, start-up frames excluded. */
  library: number;
}

export function scopeCounts(r: ProfileResponse): ScopeCounts {
  let user = 0;
  let library = 0;
  for (const fn of r.functions) {
    if (fn.is_user) user += 1;
    else if (!isStartupFrame(fn, r.totals)) library += 1;
  }
  return { user, library };
}

/** A row's share is at least `minShare` percent (self, or inclusive when it can be trusted). */
export function meetsShare(row: { selfPercent: number; inclusivePercent: number }, minShare: number, useInclusive: boolean): boolean {
  if (minShare <= 0) return true;
  return Math.max(row.selfPercent, useInclusive ? row.inclusivePercent : 0) >= minShare;
}

export interface BreakdownSegment {
  key: string;
  label: string;
  value: number;
  percent: number;
  kind: "function" | "other" | "library";
  /** First line of a user function (click-to-jump). */
  line: number | null;
}

/**
 * Where the active metric went: the `top` user functions by self cost, the rest of the
 * user code, then library code. Segments with nothing in them are left out.
 */
export function costBreakdown(r: ProfileResponse, metric: Metric, firstLine: ReadonlyMap<string, number>, top = 5): BreakdownSegment[] {
  const total = metricValue(r.totals, metric);
  if (!(total > 0)) return [];
  const share = (value: number) => Math.min(100, (100 * value) / total);
  const user = r.functions
    .filter((fn) => fn.is_user)
    .map((fn) => ({ fn, value: metricValue(fn.self_cost, metric) }))
    .filter((entry) => entry.value > 0)
    .sort((a, b) => b.value - a.value || a.fn.name.localeCompare(b.fn.name));
  const shown = user.slice(0, top);
  const userTotal = Math.min(total, metricValue(r.user_self, metric));
  const other = Math.max(0, userTotal - shown.reduce((sum, entry) => sum + entry.value, 0));
  const library = Math.max(0, total - userTotal);
  const segments: BreakdownSegment[] = shown.map(({ fn, value }) => ({
    key: `fn:${fn.name}`,
    label: fn.name,
    value,
    percent: share(value),
    kind: "function",
    line: firstLine.get(fn.name) ?? null,
  }));
  if (other > 0) segments.push({ key: "other", label: "Other user code", value: other, percent: share(other), kind: "other", line: null });
  if (library > 0) segments.push({ key: "library", label: "Library", value: library, percent: share(library), kind: "library", line: null });
  return segments;
}

export interface MixPart {
  key: "ir" | "dr" | "dw" | "hit" | "miss";
  label: string;
  value: number;
  percent: number;
}

export interface AccessMix {
  references: MixPart[];
  l1: MixPart[];
  /** Of the references that missed L1 and went on to the last-level cache. */
  ll: MixPart[];
}

function parts(entries: [MixPart["key"], string, number][]): MixPart[] {
  const total = entries.reduce((sum, [, , value]) => sum + value, 0);
  return entries.map(([key, label, value]) => ({ key, label, value, percent: total > 0 ? (100 * value) / total : 0 }));
}

/** The simulated reference mix and hit/miss proportions of a cache run. */
export function accessMix(totals: ProfileCosts): AccessMix {
  const refs = totals.ir + totals.dr + totals.dw;
  const l1 = metricValue(totals, "l1");
  const ll = metricValue(totals, "ll");
  return {
    references: parts([
      ["ir", "Instruction fetches (Ir)", totals.ir],
      ["dr", "Data reads (Dr)", totals.dr],
      ["dw", "Data writes (Dw)", totals.dw],
    ]),
    l1: parts([
      ["hit", "L1 hits", Math.max(0, refs - l1)],
      ["miss", "L1 misses", l1],
    ]),
    ll: parts([
      ["hit", "LL hits", Math.max(0, l1 - ll)],
      ["miss", "LL misses", ll],
    ]),
  };
}
