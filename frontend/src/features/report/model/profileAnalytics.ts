/**
 * What a report says about a Callgrind profile, derived with the CPU & cache tab's own
 * view model. Cache figures exist only when the backend simulated a cache, and its
 * geometry is always the one the backend reported.
 */
import type { CacheGeometry, ProfileCosts, ProfileResponse } from "../../../api/contracts";
import {
  CALL_GRAPH_UNRELIABLE,
  type FunctionRow,
  functionRows,
  geometryText,
  hotLineRows,
  type HotLineRow,
  isPartial,
  missRates,
  percentOf,
  summarize,
} from "../../profile/profileModel";
import type { FileMapper } from "../../../session/sourceFiles";
import { exitSummary } from "./auditAnalytics";

export const TOP_ROWS = 25;
export const NO_CACHE_NOTICE = "Cache simulation was off: no miss figures.";

/** Simulated miss rates as fractions. */
export interface MissRates {
  /** I1 misses per instruction fetch. */
  i1: number;
  /** D1 misses per data access. */
  d1: number;
  /** LL misses per memory reference. */
  ll: number;
  /** All L1 misses per memory reference. */
  l1Combined: number;
}

/** A function row with the source file Callgrind named (`""` when it named none). */
export type ReportFunction = FunctionRow & { file: string };
/** A line row with its file and the trimmed source text of the line. */
export type ReportLine = HotLineRow & { file: string; snippet: string };

export interface ProfileSection {
  status: ProfileResponse["status"];
  exit: string;
  partial: string | null;
  callGraphReliable: boolean;
  bindNow: boolean;
  totals: ProfileCosts;
  /** Shares of all instructions, 0–100. */
  userShare: { user: number; library: number };
  functions: ReportFunction[];
  allFunctions: ReportFunction[];
  functionsDropped: number;
  hotLines: ReportLine[];
  allLines: ReportLine[];
  cache: { geometry: CacheGeometry; geometryText: string; rates: MissRates; readWriteRatio: number | null } | null;
  hotFunction: { name: string; selfIr: number; percent: number } | null;
  notices: string[];
}

const ratio = (part: number, whole: number) => (whole > 0 ? part / whole : 0);

export function cacheRates(t: ProfileCosts): MissRates {
  return {
    i1: ratio(t.i1mr, t.ir),
    d1: ratio(t.d1mr + t.d1mw, t.dr + t.dw),
    ll: ratio(t.ilmr + t.dlmr + t.dlmw, t.ir + t.dr + t.dw),
    l1Combined: missRates(t).l1,
  };
}

/** `toBuffer` maps the files of user code to the editor buffer; library rows keep `""`. */
export function profileSection(result: ProfileResponse, code: string, topN = TOP_ROWS, toBuffer: FileMapper = (file) => file): ProfileSection {
  const sourceLines = code.split("\n");
  const options = { sort: "self", dir: "desc", metric: "ir" } as const;
  const files = new Map(result.functions.map((fn) => [`${fn.is_user ? "user" : "lib"}:${fn.name}`, fn.is_user && fn.file ? toBuffer(fn.file) : fn.file]));
  const allFunctions = functionRows(result, options).map((row) => ({ ...row, file: files.get(row.key) ?? "" }));
  const lineFiles = new Map(result.lines.map((line) => [`${line.file}:${String(line.line)}`, toBuffer(line.file)]));
  const allLines = hotLineRows(result, options).map((row) => ({ ...row, file: lineFiles.get(row.key) ?? "", snippet: (sourceLines[row.line - 1] ?? "").trim() }));
  const summary = summarize(result);
  const user = percentOf(result.user_self.ir, result.totals.ir);
  const partial = isPartial(result)
    ? result.status === "timeout"
      ? "The profile timed out: costs cover only part of the run."
      : "The cost dump was cut short: costs cover only part of the run."
    : null;

  const notices: string[] = [];
  if (!result.call_graph_reliable) notices.push(CALL_GRAPH_UNRELIABLE);
  if (partial) notices.push(`Partial profile. ${partial}`);
  if (result.cache === null) notices.push(NO_CACHE_NOTICE);
  if (result.functions_dropped > 0) notices.push(`${String(result.functions_dropped)} smaller library functions were not reported by the backend; totals still include them.`);

  return {
    status: result.status,
    exit: exitSummary(result),
    partial,
    callGraphReliable: result.call_graph_reliable,
    bindNow: result.bind_now,
    totals: result.totals,
    userShare: { user, library: result.totals.ir > 0 ? 100 - user : 0 },
    functions: allFunctions.filter((row) => row.isUser).slice(0, topN),
    allFunctions,
    functionsDropped: result.functions_dropped,
    hotLines: allLines.slice(0, topN),
    allLines,
    cache: result.cache
      ? { geometry: result.cache, geometryText: geometryText(result.cache), rates: cacheRates(result.totals), readWriteRatio: result.totals.dw > 0 ? result.totals.dr / result.totals.dw : null }
      : null,
    hotFunction: summary.hot,
    notices,
  };
}
