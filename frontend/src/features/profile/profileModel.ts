/**
 * View model of a Callgrind profile: summary figures, sortable function and hot-line
 * rows with percentage shares, simulated miss rates, and the editor's CPU heat (self
 * `Ir` per line, which sums exactly to the user code's share of the total).
 */
import type { CacheGeometry, FunctionCost, LineCost, ProfileCosts, ProfileResponse } from "../../api/contracts";
import type { FileMapper } from "../../session/sourceFiles";
import { formatCount } from "../audit/auditModel";
import { type HeatCell, heatLevel } from "../editor/coverage";

/** Why calls and inclusive costs are hidden when the backend flags the call graph unreliable. */
export const CALL_GRAPH_UNRELIABLE =
  "On arm64, Valgrind's Callgrind cannot tell plain branches from calls, so call counts and inclusive costs are hidden. Instruction counts per function and per line, and the totals, are exact.";

export type SortKey = "inclusive" | "self" | "calls" | "name" | "l1Misses" | "llMisses";
export type SortDir = "asc" | "desc";

/** `part` as a percentage of `total`, clamped to [0, 100]; 0 when there is no total. */
export function percentOf(part: number, total: number): number {
  if (!(total > 0)) return 0;
  return Math.min(100, Math.max(0, (100 * part) / total));
}

export function formatPercent(value: number): string {
  if (value === 0) return "0%";
  if (value < 0.1) return "<0.1%";
  return `${value.toFixed(value < 10 ? 1 : 0)}%`;
}

export function formatIr(value: number): string {
  return `${formatCount(value)} Ir`;
}

/** Simulated misses per memory reference (instruction fetches, reads and writes). */
export function missRates(c: ProfileCosts): { l1: number; ll: number } {
  const refs = c.ir + c.dr + c.dw;
  if (refs <= 0) return { l1: 0, ll: 0 };
  return { l1: l1Misses(c) / refs, ll: llMisses(c) / refs };
}

export function l1Misses(c: ProfileCosts): number {
  return c.i1mr + c.d1mr + c.d1mw;
}

export function llMisses(c: ProfileCosts): number {
  return c.ilmr + c.dlmr + c.dlmw;
}

interface CostRow {
  key: string;
  name: string;
  calls: number;
  self: ProfileCosts;
  inclusive: ProfileCosts;
  selfPercent: number;
  inclusivePercent: number;
}

export interface FunctionRow extends CostRow {
  isUser: boolean;
  /** First user line charged to the function (click-to-jump), or `null` for library code. */
  line: number | null;
}

export interface HotLineRow extends CostRow {
  line: number;
}

function sortValue(row: CostRow, key: SortKey): number | string {
  switch (key) {
    case "inclusive":
      return row.inclusive.ir;
    case "self":
      return row.self.ir;
    case "calls":
      return row.calls;
    case "name":
      return row.name;
    case "l1Misses":
      return l1Misses(row.self);
    case "llMisses":
      return llMisses(row.self);
  }
}

function sortRows<T extends CostRow>(rows: T[], key: SortKey, dir: SortDir): T[] {
  const sign = dir === "asc" ? 1 : -1;
  return rows.sort((a, b) => {
    const x = sortValue(a, key);
    const y = sortValue(b, key);
    const order = typeof x === "string" && typeof y === "string" ? x.localeCompare(y) : Number(x) - Number(y);
    return order !== 0 ? sign * order : a.key.localeCompare(b.key);
  });
}

function costRow(key: string, name: string, item: FunctionCost | LineCost, total: number): CostRow {
  return {
    key,
    name,
    calls: item.calls,
    self: item.self_cost,
    inclusive: item.inclusive_cost,
    selfPercent: percentOf(item.self_cost.ir, total),
    inclusivePercent: percentOf(item.inclusive_cost.ir, total),
  };
}

export function functionRows(r: ProfileResponse, sort: SortKey, dir: SortDir): FunctionRow[] {
  const firstLine = new Map<string, number>();
  for (const line of r.lines) {
    const known = firstLine.get(line.function);
    if (known === undefined || line.line < known) firstLine.set(line.function, line.line);
  }
  const rows = r.functions.map((fn) => ({
    ...costRow(`${fn.is_user ? "user" : "lib"}:${fn.name}`, fn.name, fn, r.totals.ir),
    isUser: fn.is_user,
    line: fn.is_user ? (firstLine.get(fn.name) ?? null) : null,
  }));
  return sortRows(rows, sort, dir);
}

/** The `limit` hottest user lines under `sort`. */
export function hotLineRows(r: ProfileResponse, sort: SortKey, dir: SortDir, limit = 50): HotLineRow[] {
  const rows = r.lines.map((line) => ({ ...costRow(`${line.file}:${String(line.line)}`, line.function, line, r.totals.ir), line: line.line }));
  return sortRows(rows, sort, dir).slice(0, limit);
}

export interface ProfileSummary {
  totalIr: number;
  /** Share of all instructions executed by the user's own lines. */
  userPercent: number;
  /** The user function with the most self `Ir`. */
  hot: { name: string; selfIr: number; percent: number } | null;
  /** Simulated miss rates, when the cache was simulated. */
  cache: { l1: number; ll: number } | null;
  partial: boolean;
}

export function summarize(r: ProfileResponse): ProfileSummary {
  const user = r.functions.filter((fn) => fn.is_user && fn.self_cost.ir > 0);
  const hottest = user.reduce<FunctionCost | null>((best, fn) => (best === null || fn.self_cost.ir > best.self_cost.ir ? fn : best), null);
  return {
    totalIr: r.totals.ir,
    userPercent: percentOf(r.user_self.ir, r.totals.ir),
    hot: hottest ? { name: hottest.name, selfIr: hottest.self_cost.ir, percent: percentOf(hottest.self_cost.ir, r.totals.ir) } : null,
    cache: r.cache ? missRates(r.totals) : null,
    partial: isPartial(r),
  };
}

/** Costs exist but do not cover a whole run: stopped by the timeout, or a cut dump. */
export function isPartial(r: ProfileResponse): boolean {
  return r.status === "timeout" || (r.status === "completed" && !r.complete);
}

/** The profile has per-line costs worth drawing (completed or partial). */
export function hasLineCosts(r: ProfileResponse): boolean {
  return (r.status === "completed" || r.status === "timeout") && r.lines.some((line) => line.self_cost.ir > 0);
}

/** CPU heat of buffer `file`: logarithmic in each line's self `Ir` against the hottest line. */
export function cpuHeat(r: ProfileResponse, file: string, toBuffer: FileMapper): HeatCell[] {
  const own = r.lines.filter((line) => line.line > 0 && line.self_cost.ir > 0 && toBuffer(line.file) === file);
  const hottest = Math.log1p(Math.max(0, ...own.map((line) => line.self_cost.ir)));
  const suffix = isPartial(r) ? " · partial profile" : "";
  return own
    .map((line) => ({
      line: line.line,
      level: heatLevel(line.self_cost.ir, hottest),
      tooltip: `Line ${String(line.line)} · ${formatIr(line.self_cost.ir)} (${formatPercent(percentOf(line.self_cost.ir, r.totals.ir))} of all) in ${line.function}${suffix}`,
    }))
    .sort((a, b) => a.line - b.line);
}

function size(bytes: number): string {
  if (bytes >= 1 << 20 && bytes % (1 << 20) === 0) return `${String(bytes / (1 << 20))} MiB`;
  if (bytes >= 1 << 10 && bytes % (1 << 10) === 0) return `${String(bytes / (1 << 10))} KiB`;
  return `${String(bytes)} B`;
}

/** The simulated geometry, always labelled as simulated: `I1 32 KiB 8-way · … · 64 B lines`. */
export function geometryText(geometry: CacheGeometry): string {
  const lines = new Set(geometry.levels.map((level) => level.line_bytes));
  const levels = geometry.levels.map((level) => `${level.name} ${size(level.size_bytes)} ${String(level.associativity)}-way${lines.size > 1 ? ` ${String(level.line_bytes)} B lines` : ""}`);
  if (lines.size === 1) levels.push(`${String([...lines][0])} B lines`);
  return `Simulated cache, not your CPU: ${levels.join(" · ")}`;
}
