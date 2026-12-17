/** What a report says about a Memcheck audit, derived with the audit tab's own view model. */
import type { AuditResponse, HeapSiteCost, ValgrindFrame } from "../../../api/contracts";
import {
  auditPartial,
  errorCount,
  heapSiteRows,
  type HeapSiteRow,
  isLeak,
  kindLabel,
  type LeakCategory,
  leakCategories,
  lostBytes,
  userLocation,
  type Verdict,
  verdictOf,
} from "../../audit/auditModel";
import type { FileMapper } from "../../../session/sourceFiles";

export interface Finding {
  kind: string;
  label: string;
  what: string;
  /** The user line the record points at (`""` / `0` when it names none). */
  file: string;
  line: number;
  function: string;
  occurrences: number;
  bytesLeaked: number;
  /** The whole stack, library frames included. */
  stack: ValgrindFrame[];
  /** Auxiliary notes (where a block was allocated or freed) and their stacks. */
  aux: { text: string; stack: ValgrindFrame[] }[];
  isLeak: boolean;
}

export interface KindCount {
  kind: string;
  label: string;
  records: number;
  occurrences: number;
}

export interface AuditSection {
  verdict: Verdict;
  exit: string;
  status: AuditResponse["status"];
  errorCount: number;
  lostBytes: number;
  leaks: LeakCategory[];
  byKind: KindCount[];
  sites: HeapSiteRow[];
  /** The same sites with their raw byte and block counts, for tables that want numbers. */
  siteCosts: HeapSiteCost[];
  findings: Finding[];
  partial: string | null;
}

/** `exit code 0`, `killed by SIGSEGV`, or `—` when the run did not end on its own. */
export function exitSummary(result: { exit_code: number | null; signal: string | null }): string {
  if (result.signal) return `killed by ${result.signal}`;
  if (result.exit_code !== null) return `exit code ${String(result.exit_code)}`;
  return "—";
}

/** `toBuffer`: the recorded file → editor buffer seam (identity when not given). */
export function auditSection(result: AuditResponse, toBuffer: FileMapper = (file) => file): AuditSection {
  const userFrames = (stack: ValgrindFrame[]): ValgrindFrame[] =>
    stack.map((f) => (f.is_user_code ? { ...f, file: toBuffer(f.file) } : f));
  const byKind = new Map<string, KindCount>();
  const findings = result.errors.map((d): Finding => {
    const entry = byKind.get(d.kind) ?? { kind: d.kind, label: kindLabel(d.kind), records: 0, occurrences: 0 };
    entry.records += 1;
    entry.occurrences += Math.max(1, d.occurrences);
    byKind.set(d.kind, entry);
    const at = userLocation(d);
    return {
      kind: d.kind,
      label: kindLabel(d.kind),
      what: d.what,
      file: at ? toBuffer(at.file) : "",
      line: at?.line ?? 0,
      function: at?.fn ?? "",
      occurrences: Math.max(1, d.occurrences),
      bytesLeaked: d.bytes_leaked,
      stack: userFrames(d.stack),
      aux: d.aux.map((a) => ({ text: a.text, stack: userFrames(a.stack) })),
      isLeak: isLeak(d),
    };
  });
  const verdict = verdictOf(result);
  return {
    verdict,
    exit: exitSummary(result),
    status: result.status,
    errorCount: errorCount(result.errors),
    lostBytes: lostBytes(result.leak_summary),
    leaks: leakCategories(result.leak_summary),
    byKind: [...byKind.values()],
    sites: heapSiteRows(result.heap_sites).map((site) => ({ ...site, file: toBuffer(site.file) })),
    siteCosts: result.heap_sites.map((site) => ({ ...site, file: toBuffer(site.file) })),
    findings,
    partial: result.status === "timeout" ? `${verdict.title}: ${verdict.detail}` : auditPartial(result),
  };
}
