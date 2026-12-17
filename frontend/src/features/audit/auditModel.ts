/**
 * View model of a Valgrind Memcheck report: verdict, leak categories, heap balance,
 * diagnostics grouped by category, and the source lines they point at. Pure, so the
 * panel only renders what this module derives from the backend's `AuditResponse`.
 */
import type { AuditResponse, HeapSiteCost, LeakSummary, ValgrindDiagnostic, ValgrindFrame } from "../../api/contracts";
import { type HeatCell, heatLevel } from "../editor/coverage";

export type Tone = "rose" | "orange" | "amber" | "sky" | "emerald" | "slate";

// ------------------------------------------------------------------ formatting
const NUMBER = new Intl.NumberFormat("en-US");

export function formatCount(value: number): string {
  return NUMBER.format(value);
}

export function formatBytes(value: number): string {
  return `${NUMBER.format(value)} B`;
}

export function plural(count: number, one: string, many = `${one}s`): string {
  return `${formatCount(count)} ${count === 1 ? one : many}`;
}

// ------------------------------------------------------------------ kinds
const KIND_LABELS: Readonly<Record<string, string>> = {
  InvalidRead: "Invalid read",
  InvalidWrite: "Invalid write",
  InvalidJump: "Invalid jump",
  InvalidFree: "Invalid free",
  MismatchedFree: "Mismatched free",
  ReallocSizeZero: "realloc() of size 0",
  Overlap: "Overlapping copy",
  InvalidMemPool: "Invalid memory pool",
  UninitCondition: "Uninitialised condition",
  UninitValue: "Uninitialised value",
  SyscallParam: "Uninitialised syscall argument",
  ClientCheck: "Client check failed",
  FishyValue: "Suspicious size argument",
  Leak_DefinitelyLost: "Definitely lost",
  Leak_IndirectlyLost: "Indirectly lost",
  Leak_PossiblyLost: "Possibly lost",
  Leak_StillReachable: "Still reachable",
};

export function isLeak(diagnostic: Pick<ValgrindDiagnostic, "kind">): boolean {
  return diagnostic.kind.startsWith("Leak_");
}

/** `InvalidRead` → `Invalid read`; unknown kinds are split at case changes. */
export function kindLabel(kind: string): string {
  const known = KIND_LABELS[kind];
  if (known) return known;
  const words = kind.replace(/^Leak_/, "").replace(/([a-z0-9])([A-Z])/g, "$1 $2").replace(/_/g, " ").toLowerCase();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

// ------------------------------------------------------------------ verdict
export interface Verdict {
  tone: "clean" | "issues" | "warning" | "failed";
  title: string;
  detail: string;
}

/** Leaked bytes Valgrind counts as lost (still reachable memory is reported apart). */
export function lostBytes(summary: LeakSummary): number {
  return summary.definitely_lost_bytes + summary.indirectly_lost_bytes + summary.possibly_lost_bytes;
}

/** Memory errors, counting every time an error context fired (leak records excluded). */
export function errorCount(errors: readonly ValgrindDiagnostic[]): number {
  return errors.filter((e) => !isLeak(e)).reduce((sum, e) => sum + Math.max(1, e.occurrences), 0);
}

export function leakRecordCount(errors: readonly ValgrindDiagnostic[]): number {
  return errors.filter(isLeak).length;
}

/**
 * Issues behind the Memory audit tab badge: memory errors plus leak records. A timed-out
 * or failed audit still lists the diagnostics Valgrind reported before it stopped (as the
 * panel shows them); only a compile error has none.
 */
export function auditIssueCount(result: Pick<AuditResponse, "status" | "errors"> | null): number {
  if (!result || result.status === "compile_error") return 0;
  return errorCount(result.errors) + leakRecordCount(result.errors);
}

function exitText(result: Pick<AuditResponse, "exit_code" | "signal">): string {
  if (result.signal) return `The program was killed by ${result.signal}.`;
  if (result.exit_code !== null) return `The program exited with code ${String(result.exit_code)}.`;
  return "";
}

/**
 * Why a finished audit covers only part of the run, or `null` when it covers all of it:
 * Memcheck timed out, or completed but its report was cut off (the backend then sets
 * `detail` on a `completed` audit).
 */
export function auditPartial(result: AuditResponse): string | null {
  if (result.status === "timeout") return verdictOf(result).detail;
  return result.status === "completed" ? result.detail : null;
}

export function verdictOf(result: AuditResponse): Verdict {
  if (result.status === "compile_error") {
    return { tone: "failed", title: "Compilation failed", detail: "Valgrind did not run: fix the compiler errors below and audit again." };
  }
  if (result.status === "timeout") {
    return { tone: "warning", title: "Audit timed out", detail: result.detail ?? "The program did not finish under Valgrind in time." };
  }
  if (result.status === "error") {
    return { tone: "failed", title: "Audit failed", detail: result.detail ?? "Valgrind could not complete the audit." };
  }
  const exit = exitText(result);
  if (result.is_clean) {
    const heap = result.heap_summary;
    return {
      tone: "clean",
      title: "No memory errors or leaks",
      detail: [heap.total_allocs === 0 ? "The program made no heap allocations." : `All ${plural(heap.total_allocs, "allocation")} were freed.`, exit]
        .filter(Boolean)
        .join(" "),
    };
  }
  const errors = errorCount(result.errors);
  const lost = lostBytes(result.leak_summary);
  const reachable = result.leak_summary.still_reachable_bytes;
  const parts = [plural(errors, "memory error")];
  if (lost > 0) parts.push(`${formatBytes(lost)} leaked`);
  if (reachable > 0) parts.push(`${formatBytes(reachable)} still reachable`);
  // Not clean yet nothing found: the report itself is incomplete, and `detail` says why.
  const found = result.errors.length > 0 || lost > 0 || reachable > 0;
  return {
    tone: found || !result.detail ? "issues" : "warning",
    title: parts.join(" · "),
    detail: [result.detail, exit].filter(Boolean).join(" "),
  };
}

// ------------------------------------------------------------------ summary cards
export interface LeakCategory {
  key: "definitely" | "indirectly" | "possibly" | "reachable";
  label: string;
  bytes: number;
  blocks: number;
  tone: Tone;
  description: string;
}

export function leakCategories(summary: LeakSummary): LeakCategory[] {
  return [
    {
      key: "definitely",
      label: "Definitely lost",
      bytes: summary.definitely_lost_bytes,
      blocks: summary.definitely_lost_blocks,
      tone: "rose",
      description: "No pointer to the block remains: a certain leak.",
    },
    {
      key: "indirectly",
      label: "Indirectly lost",
      bytes: summary.indirectly_lost_bytes,
      blocks: summary.indirectly_lost_blocks,
      tone: "orange",
      description: "Only reachable through blocks that are themselves lost.",
    },
    {
      key: "possibly",
      label: "Possibly lost",
      bytes: summary.possibly_lost_bytes,
      blocks: summary.possibly_lost_blocks,
      tone: "amber",
      description: "Only an interior pointer into the block remains.",
    },
    {
      key: "reachable",
      label: "Still reachable",
      bytes: summary.still_reachable_bytes,
      blocks: summary.still_reachable_blocks,
      tone: "sky",
      description: "A pointer still exists at exit, but the block was never freed.",
    },
  ];
}

export interface HeapBalance {
  allocs: number;
  frees: number;
  unfreed: number;
  /** Share of allocations that were freed, 0–100. */
  freedPercent: number;
  bytesAllocated: number;
  inUseBytes: number;
  inUseBlocks: number;
}

export function heapBalance(result: Pick<AuditResponse, "heap_summary">): HeapBalance {
  const heap = result.heap_summary;
  return {
    allocs: heap.total_allocs,
    frees: heap.total_frees,
    unfreed: Math.max(0, heap.total_allocs - heap.total_frees),
    freedPercent: heap.total_allocs > 0 ? Math.min(100, Math.round((heap.total_frees / heap.total_allocs) * 100)) : 100,
    bytesAllocated: heap.total_bytes_allocated,
    inUseBytes: heap.in_use_at_exit_bytes,
    inUseBlocks: heap.in_use_at_exit_blocks,
  };
}

// ------------------------------------------------------------------ categories
export interface DiagnosticCategory {
  key: string;
  title: string;
  description: string;
  tone: Tone;
  diagnostics: ValgrindDiagnostic[];
}

interface CategorySpec {
  key: string;
  title: string;
  description: string;
  tone: Tone;
  kinds: readonly string[];
}

const CATEGORIES: readonly CategorySpec[] = [
  {
    key: "access",
    title: "Invalid memory access",
    description: "Reads or writes outside an allocated block, or into freed memory.",
    tone: "rose",
    kinds: ["InvalidRead", "InvalidWrite", "InvalidJump"],
  },
  {
    key: "free",
    title: "Invalid or mismatched free",
    description: "free() of a pointer that is not the start of a live heap block.",
    tone: "rose",
    kinds: ["InvalidFree", "MismatchedFree", "ReallocSizeZero", "InvalidMemPool"],
  },
  {
    key: "uninit",
    title: "Uninitialised values",
    description: "A decision or system call depends on memory that was never written.",
    tone: "amber",
    kinds: ["UninitCondition", "UninitValue", "SyscallParam"],
  },
  { key: "leak-definite", title: "Definitely lost", description: "Leaked blocks with no remaining pointer.", tone: "rose", kinds: ["Leak_DefinitelyLost"] },
  { key: "leak-indirect", title: "Indirectly lost", description: "Leaked blocks reachable only from other lost blocks.", tone: "orange", kinds: ["Leak_IndirectlyLost"] },
  { key: "leak-possible", title: "Possibly lost", description: "Blocks kept alive only by interior pointers.", tone: "amber", kinds: ["Leak_PossiblyLost"] },
  { key: "leak-reachable", title: "Still reachable", description: "Blocks never freed but still pointed at on exit.", tone: "sky", kinds: ["Leak_StillReachable"] },
];

/** Diagnostics grouped by category, most severe first; empty categories are dropped. */
export function categorize(errors: readonly ValgrindDiagnostic[]): DiagnosticCategory[] {
  const known = new Set(CATEGORIES.flatMap((c) => c.kinds));
  const groups: DiagnosticCategory[] = CATEGORIES.map(({ kinds, ...spec }) => ({ ...spec, diagnostics: errors.filter((e) => kinds.includes(e.kind)) }));
  const other = errors.filter((e) => !known.has(e.kind));
  if (other.length > 0) {
    // Unknown leak kinds still belong with leaks; anything else is another memory error.
    const leaks = other.filter(isLeak);
    const rest = other.filter((e) => !isLeak(e));
    if (rest.length > 0) groups.splice(3, 0, { key: "other", title: "Other memory errors", description: "Further Memcheck diagnostics.", tone: "amber", diagnostics: rest });
    if (leaks.length > 0) groups.push({ key: "leak-other", title: "Other leaks", description: "Further leak records.", tone: "slate", diagnostics: leaks });
  }
  return groups.filter((g) => g.diagnostics.length > 0);
}

// ------------------------------------------------------------------ source locations
export interface SourceLocation {
  file: string;
  line: number;
  fn: string;
}

export function isUserFrame(frame: ValgrindFrame): boolean {
  return frame.is_user_code && frame.line > 0;
}

/** The program line a diagnostic points at: its own location, else its first user frame. */
export function userLocation(diagnostic: ValgrindDiagnostic): SourceLocation | null {
  const frame = diagnostic.stack.find(isUserFrame);
  if (diagnostic.line > 0 && diagnostic.file && (frame === undefined || frame.file === diagnostic.file)) {
    // The backend sends "" when Valgrind named no function.
    const fn = diagnostic.function !== "" ? diagnostic.function : (frame?.fn ?? "");
    return { file: diagnostic.file, line: diagnostic.line, fn };
  }
  return frame ? { file: frame.file, line: frame.line, fn: frame.fn } : null;
}

export interface EditorMarker {
  line: number;
  severity: "error" | "warning";
  messages: string[];
}

/** One marker per source line: errors outrank leaks; messages keep report order. */
export function editorMarkers(errors: readonly ValgrindDiagnostic[]): EditorMarker[] {
  const byLine = new Map<number, EditorMarker>();
  for (const diagnostic of errors) {
    const location = userLocation(diagnostic);
    if (!location) continue;
    const severity = isLeak(diagnostic) ? "warning" : "error";
    const message = `${kindLabel(diagnostic.kind)}: ${diagnostic.what}`;
    const marker = byLine.get(location.line);
    if (marker) {
      if (severity === "error") marker.severity = "error";
      marker.messages.push(message);
    } else {
      byLine.set(location.line, { line: location.line, severity, messages: [message] });
    }
  }
  return [...byLine.values()].sort((a, b) => a.line - b.line);
}

// ------------------------------------------------------------------ allocation sites
export interface HeapSiteRow {
  key: string;
  line: number;
  file: string;
  fn: string;
  allocs: string;
  allocated: string;
  freed: string;
  inUseAtExit: string;
  callees: string;
}

function bytesInBlocks(bytes: number, blocks: number): string {
  return bytes === 0 && blocks === 0 ? "—" : `${formatBytes(bytes)} (${plural(blocks, "block")})`;
}

/** One table row per allocation site, in the backend's order (most bytes allocated first). */
export function heapSiteRows(sites: readonly HeapSiteCost[]): HeapSiteRow[] {
  return sites.map((site) => ({
    key: `${site.file}:${String(site.line)}`,
    line: site.line,
    file: site.file,
    fn: site.function,
    allocs: formatCount(site.total_blocks),
    allocated: formatBytes(site.total_bytes),
    freed: bytesInBlocks(site.freed_bytes, site.freed_blocks),
    inUseAtExit: bytesInBlocks(site.cur_bytes, site.cur_blocks),
    callees: site.callees.join(", "),
  }));
}

/** The bytes a site is levelled by: what it allocated, or what it freed for a free-only site. */
function siteWeight(site: HeapSiteCost): number {
  return site.total_bytes > 0 ? site.total_bytes : site.freed_bytes;
}

function siteTooltip(site: HeapSiteCost): string {
  const parts = [`Line ${String(site.line)}`];
  if (site.total_blocks > 0) parts.push(plural(site.total_blocks, "alloc"));
  if (site.total_bytes > 0) parts.push(`${formatBytes(site.total_bytes)} allocated`);
  if (site.freed_bytes > 0) parts.push(`${formatBytes(site.freed_bytes)} freed`);
  if (site.cur_bytes > 0) parts.push(`${formatBytes(site.cur_bytes)} in use at exit`);
  if (site.callees.length > 0) parts.push(`via ${site.callees.join(", ")}`);
  return parts.join(" · ");
}

/**
 * Allocation heat of the sites in buffer `file`, by line: logarithmic in the bytes each
 * site allocated (freed, for a free-only site) against the largest site.
 */
export function allocationHeat(sites: readonly HeapSiteCost[], file: string, toBuffer: (auditFile: string) => string = (f) => f): HeatCell[] {
  const own = sites.filter((site) => toBuffer(site.file) === file && site.line > 0);
  const hottest = Math.log1p(Math.max(0, ...own.map(siteWeight)));
  return own
    .map((site) => ({ line: site.line, level: heatLevel(siteWeight(site), hottest), tooltip: siteTooltip(site) }))
    .sort((a, b) => a.line - b.line);
}
