/**
 * The report's data: one pure function from a snapshot of the session (`ReportInput`) and
 * the dialog's choices to everything a formatter prints. A section is in the report only
 * when it was chosen, has a result, and was produced from the program being reported.
 */
import type {
  AuditResponse,
  CacheGeometry,
  ExecutionSnapshot,
  ProfileResponse,
  RecordingWindow,
  TerminalEvent,
  TraceMode,
  TraceStartRequest,
} from "../../../api/contracts";
import { leakRecordCount, verdictOf } from "../../audit/auditModel";
import type { AuditedSource } from "../../../session/auditStore";
import type { ProfiledSource } from "../../../session/profileStore";
import { singleSourceMapper } from "../../../session/sourceFiles";
import type { WorkspaceState } from "../../../session/workspaceStore";
import { type AuditSection, auditSection, exitSummary } from "./auditAnalytics";
import { type ProfileSection, profileSection } from "./profileAnalytics";
import { type AppendixId, appendixOffered, type SectionId } from "./reportTypes";
import { type AllocatorStats, allocatorStats, type HeapPoint, type HeapSeries, heapSeries, recordedStopCoverage, type StopCoverage } from "./traceAnalytics";

export interface ReportInput {
  workspace: Pick<WorkspaceState, "code" | "stdin" | "sourceName" | "presetId" | "window">;
  trace: { frames: ExecutionSnapshot[]; terminal: TerminalEvent | null; request: TraceStartRequest | null; partial: string | null } | null;
  audit: { result: AuditResponse; source: AuditedSource; durationMs: number | null } | null;
  profile: { result: ProfileResponse; source: ProfiledSource; durationMs: number | null } | null;
  demo: boolean;
}

export interface ReportOptions {
  sections: ReadonlySet<SectionId>;
  appendices: ReadonlySet<AppendixId>;
}

export interface ReportMeta {
  generatedAt: string;
  tracelabVersion: string;
  sourceSha256: string;
  compileFlags: readonly string[];
  sourceName: string;
  demo: boolean;
}

export interface ExecutiveSummary {
  exitStatus: string | null;
  memcheckErrors: number | null;
  leakedBytes: number | null;
  leakRecords: number | null;
  peakHeapBytes: number | null;
  totalIr: number | null;
  hotFunction: string | null;
  i1MissRate: number | null;
  d1MissRate: number | null;
  llMissRate: number | null;
}

export interface TraceSection {
  mode: TraceMode;
  window: RecordingWindow | null;
  steps: number;
  exit: string;
  partial: string | null;
  heap: HeapSeries;
  /** Every stop's heap figures (the chart's series is downsampled). */
  heapPoints: HeapPoint[];
  allocator: AllocatorStats;
  coverage: StopCoverage;
  stdout: string;
  terminal: TerminalEvent | null;
}

export interface ReportFailure {
  section: SectionId;
  title: string;
  detail: string;
}

export interface ReportData {
  meta: ReportMeta;
  options: ReportOptions;
  source: { code: string; stdin: string; lines: number };
  summary: ExecutiveSummary;
  trace: TraceSection | null;
  audit: AuditSection | null;
  profile: ProfileSection | null;
  methodology: { traceMode: TraceMode | null; window: RecordingWindow | null; bindNow: boolean | null; callGraphReliable: boolean | null; cache: CacheGeometry | null };
  appendices: { fullTables: boolean; stackTraces: boolean; rawLogs: { label: string; text: string }[] | null };
  failures: ReportFailure[];
}

function traceExit(terminal: TerminalEvent | null): string {
  if (terminal?.event === "completed") return exitSummary(terminal);
  if (terminal?.event === "error") return terminal.error_type;
  if (terminal?.event === "compile_error") return "compile error";
  return "—";
}

function traceStdout(trace: NonNullable<ReportInput["trace"]>): string {
  const parts = trace.frames.map((f) => f.stdout_delta ?? "");
  if (trace.terminal?.event === "completed") parts.push(trace.terminal.stdout_delta ?? "");
  return parts.join("");
}

function buildTrace(trace: NonNullable<ReportInput["trace"]>, workspace: ReportInput["workspace"]): TraceSection {
  const mode = trace.request?.trace_mode ?? "into";
  const window = trace.request?.window ?? null;
  return {
    mode,
    window,
    steps: trace.frames.length,
    exit: traceExit(trace.terminal),
    partial: trace.partial,
    heap: heapSeries(trace.frames),
    heapPoints: heapSeries(trace.frames, Number.MAX_SAFE_INTEGER).points,
    allocator: allocatorStats(trace.frames, trace.terminal),
    coverage: recordedStopCoverage({
      code: workspace.code,
      file: workspace.sourceName,
      frames: trace.frames,
      toBuffer: singleSourceMapper(workspace.sourceName),
      traceMode: mode,
      window,
      partial: trace.partial !== null,
    }),
    stdout: traceStdout(trace),
    terminal: trace.terminal,
  };
}

const DIFFERENT_SOURCE = "Produced from a different source";

function sameProgram(source: { code: string; stdin: string }, workspace: ReportInput["workspace"]): boolean {
  return source.code === workspace.code && source.stdin === workspace.stdin;
}

export function buildReport(input: ReportInput, chosen: ReportOptions, meta: ReportMeta, known: readonly ReportFailure[] = []): ReportData {
  // An appendix kept from before its section was unchecked is not in the report, as the
  // dialog shows it (disabled and unchecked).
  const options: ReportOptions = { sections: chosen.sections, appendices: new Set([...chosen.appendices].filter((id) => appendixOffered(id, chosen.sections))) };
  const failures: ReportFailure[] = [...known];
  const fail = (section: SectionId, title: string, detail: string) => {
    if (!failures.some((f) => f.section === section)) failures.push({ section, title, detail });
  };
  const wanted = (id: SectionId) => options.sections.has(id) && !known.some((f) => f.section === id);
  const { workspace } = input;
  const stale = "This result was produced from another version of the program or its input; run it again to include it.";

  let trace: TraceSection | null = null;
  if (wanted("trace") && input.trace) {
    const request = input.trace.request;
    if (request === null || !sameProgram({ code: request.code, stdin: request.stdin ?? "" }, workspace)) fail("trace", DIFFERENT_SOURCE, stale);
    else trace = buildTrace(input.trace, workspace);
  }

  let audit: AuditSection | null = null;
  if (wanted("audit") && input.audit) {
    const { result, source } = input.audit;
    if (!sameProgram(source, workspace)) fail("audit", DIFFERENT_SOURCE, stale);
    else if (result.status === "compile_error" || result.status === "error") fail("audit", verdictOf(result).title, result.compile_error ?? verdictOf(result).detail);
    else audit = auditSection(result, singleSourceMapper(workspace.sourceName));
  }

  let profile: ProfileSection | null = null;
  if (wanted("profile") && input.profile) {
    const { result, source } = input.profile;
    if (!sameProgram(source, workspace)) fail("profile", DIFFERENT_SOURCE, stale);
    else if (result.status === "compile_error" || result.status === "error") fail("profile", result.status === "compile_error" ? "Compilation failed" : "Profile failed", result.compile_error ?? result.detail ?? "");
    else profile = profileSection(result, workspace.code, undefined, singleSourceMapper(workspace.sourceName));
  }

  const rates = profile?.cache?.rates ?? null;
  const summary: ExecutiveSummary = {
    exitStatus: trace?.exit ?? audit?.exit ?? profile?.exit ?? null,
    memcheckErrors: audit?.errorCount ?? null,
    leakedBytes: audit?.lostBytes ?? null,
    leakRecords: audit && input.audit ? leakRecordCount(input.audit.result.errors) : null,
    peakHeapBytes: trace ? (trace.heap.peak?.bytes ?? 0) : null,
    totalIr: profile?.totals.ir ?? null,
    hotFunction: profile?.hotFunction?.name ?? null,
    i1MissRate: rates?.i1 ?? null,
    d1MissRate: rates?.d1 ?? null,
    llMissRate: rates?.ll ?? null,
  };

  let rawLogs: { label: string; text: string }[] | null = null;
  if (options.appendices.has("rawLogs")) {
    const logs: { label: string; text: string }[] = [];
    const add = (label: string, text: string) => {
      if (text !== "") logs.push({ label, text });
    };
    if (trace) add("Program output under GDB (stdout)", trace.stdout);
    if (audit && input.audit) {
      add("Program output under Memcheck (stdout)", input.audit.result.stdout);
      add("Program errors under Memcheck (stderr)", input.audit.result.stderr);
      // The backend already strips the `==pid==` prefixes and sandbox paths from both logs.
      add("Memcheck log", input.audit.result.log);
    }
    if (profile && input.profile) {
      add("Program output under Callgrind (stdout)", input.profile.result.stdout);
      add("Program errors under Callgrind (stderr)", input.profile.result.stderr);
      add("Callgrind log", input.profile.result.log);
    }
    rawLogs = logs;
  }

  return {
    meta,
    options,
    source: { code: workspace.code, stdin: workspace.stdin, lines: workspace.code === "" ? 0 : workspace.code.replace(/\n$/, "").split("\n").length },
    summary,
    trace,
    audit,
    profile,
    methodology: {
      traceMode: trace?.mode ?? null,
      window: trace?.window ?? null,
      bindNow: profile?.bindNow ?? null,
      callGraphReliable: profile?.callGraphReliable ?? null,
      cache: profile?.cache?.geometry ?? null,
    },
    appendices: { fullTables: options.appendices.has("fullTables"), stackTraces: options.appendices.has("stackTraces"), rawLogs },
    failures,
  };
}
