/**
 * Whether each report section can be exported as it is, must be (re-)run first, or cannot
 * run at all. Pure: a function of a snapshot of the session stores and the dialog's
 * profile options, so the dialog and the tests read the same rules.
 */
import type { RecordingWindow, TraceStartRequest } from "../../../api/contracts";
import { auditPartial, verdictOf } from "../../audit/auditModel";
import { isPartial } from "../../profile/profileModel";
import { type AuditState } from "../../../session/auditStore";
import { isStale } from "../../../session/onDemandStore";
import { type ProfileState } from "../../../session/profileStore";
import type { TraceState } from "../../../session/traceStore";
import type { WorkspaceState } from "../../../session/workspaceStore";
import type { ProfileRunOptions, SectionId, SectionStatus } from "./reportTypes";

/** What the report reads of a trace: its frames only by count, which a 40 ms flush changes. */
export type TraceFacts = Pick<TraceState, "status" | "terminal" | "lastRequest"> & { frameCount: number };

export function traceFacts(state: Pick<TraceState, "status" | "frames" | "terminal" | "lastRequest">): TraceFacts {
  return { status: state.status, frameCount: state.frames.length, terminal: state.terminal, lastRequest: state.lastRequest };
}

export interface StatusInput {
  demo: boolean;
  workspace: Pick<WorkspaceState, "code" | "stdin" | "window">;
  trace: TraceFacts & Pick<TraceState, "traceMode" | "failure">;
  audit: Pick<AuditState, "status" | "result" | "source" | "failure">;
  profile: Pick<ProfileState, "status" | "result" | "source" | "failure">;
  profileOptions: ProfileRunOptions;
}

const READY: SectionStatus = { kind: "ready", partial: null };

/** Whether two recording windows bound the same stops (an absent `hit` is the first). */
export function sameWindow(a: RecordingWindow | null | undefined, b: RecordingWindow | null | undefined): boolean {
  const norm = (w: RecordingWindow | null | undefined) =>
    JSON.stringify({ start: w?.start ? { line: w.start.line, hit: w.start.hit ?? 1 } : null, stop: w?.stop ? { line: w.stop.line, hit: w.stop.hit ?? 1 } : null });
  return norm(a) === norm(b);
}


/**
 * Whether the trace store holds a recording to report: frames, or a run that completed
 * without recording any (a recording window whose start the program never reached).
 */
export function hasTrace(trace: Pick<TraceFacts, "frameCount" | "terminal">): boolean {
  return trace.frameCount > 0 || trace.terminal?.event === "completed";
}

/** Why a recorded trace does not cover what was asked of it, or `null`. */
export function tracePartial(trace: TraceFacts): string | null {
  const { terminal } = trace;
  if (trace.status === "cancelled") return `Stopped by the user after ${String(trace.frameCount)} recorded steps.`;
  if (terminal?.event === "error") return `${terminal.error_type}: ${terminal.detail}`;
  if (terminal?.event === "completed" && terminal.window) {
    const { window } = terminal;
    if (!window.start_reached) return "The recording window's start was never reached.";
    // The outcome names the stop line only once reached, so the request says which was missed.
    const stop = trace.lastRequest?.window?.stop;
    if (stop && !window.stop_reached) return `The program ended before the recording window's stop (line ${String(stop.line)}).`;
  }
  return null;
}

function traceOutdated(request: TraceStartRequest | null, input: StatusInput): string | null {
  if (request === null) return "The trace's source is unknown.";
  const { workspace, trace } = input;
  if (request.code !== workspace.code) return "The source changed since the trace.";
  if ((request.stdin ?? "") !== workspace.stdin) return "The program input (stdin) changed since the trace.";
  if ((request.trace_mode ?? "into") !== trace.traceMode) return `The trace mode changed to step ${trace.traceMode === "over" ? "over" : "into"}.`;
  if (!sameWindow(request.window, workspace.window)) return "The recording window changed since the trace.";
  return null;
}

function traceStatus(input: StatusInput): SectionStatus {
  const { trace } = input;
  if (trace.status === "connecting" || trace.status === "streaming") {
    // A run of another program or window is replaced by the export, not awaited.
    const reason = trace.lastRequest ? traceOutdated(trace.lastRequest, input) : null;
    return reason ? { kind: "outdated", reason } : { kind: "running" };
  }
  if (!hasTrace(trace)) {
    if (input.demo) return { kind: "needsBackend" };
    const failure = trace.failure;
    if (failure && failure.kind !== "import") return { kind: "failed", title: failure.title, detail: failure.detail };
    return { kind: "missing" };
  }
  const partial = tracePartial(trace);
  // The static demo cannot re-record: a loaded recording is what there is.
  if (input.demo) return { kind: "ready", partial };
  const reason = traceOutdated(trace.lastRequest, input);
  return reason ? { kind: "outdated", reason } : { kind: "ready", partial };
}

type OnDemand = StatusInput["audit"] | StatusInput["profile"];

/** The parts shared by the audit and profile stores; `null` when the result itself decides. */
function requestStatus(state: OnDemand, input: StatusInput): SectionStatus | null {
  if (input.demo) return { kind: "needsBackend" };
  if (state.status === "running") return { kind: "running" };
  if (state.status === "failed" && state.failure) return { kind: "failed", title: state.failure.title, detail: state.failure.detail };
  if (state.result === null) return { kind: "missing" };
  if (isStale(state, input.workspace.code, input.workspace.stdin)) return { kind: "outdated", reason: "The source or stdin changed since this run." };
  return null;
}

function auditStatus(input: StatusInput): SectionStatus {
  const early = requestStatus(input.audit, input);
  if (early) return early;
  const result = input.audit.result;
  if (result === null) return { kind: "missing" };
  if (result.status === "compile_error" || result.status === "error") {
    const verdict = verdictOf(result);
    return { kind: "failed", title: verdict.title, detail: result.compile_error ?? verdict.detail };
  }
  const partial = auditPartial(result);
  return partial === null ? READY : { kind: "ready", partial };
}

function profileStatus(input: StatusInput): SectionStatus {
  const early = requestStatus(input.profile, input);
  if (early) return early;
  const result = input.profile.result;
  if (result === null) return { kind: "missing" };
  if (result.status === "compile_error" || result.status === "error") {
    return { kind: "failed", title: result.status === "compile_error" ? "Compilation failed" : "Profile failed", detail: result.compile_error ?? result.detail ?? "" };
  }
  const { simulateCache, bindNow } = input.profileOptions;
  if (simulateCache !== (result.cache !== null)) return { kind: "outdated", reason: simulateCache ? "The report asks for a simulated cache." : "The report asks for a profile without cache simulation." };
  if (bindNow !== result.bind_now) return { kind: "outdated", reason: `The report asks for LD_BIND_NOW ${bindNow ? "on" : "off"}.` };
  if (isPartial(result)) return { kind: "ready", partial: result.status === "timeout" ? "The profile timed out: costs cover only part of the run." : "The cost dump was cut short: costs cover only part of the run." };
  return READY;
}

export function sectionStatus(id: SectionId, input: StatusInput): SectionStatus {
  switch (id) {
    case "source":
      return READY;
    case "trace":
      return traceStatus(input);
    case "audit":
      return auditStatus(input);
    case "profile":
      return profileStatus(input);
  }
}

/** An export of this section first (re-)runs its analysis. */
export function needsRun(status: SectionStatus): boolean {
  return status.kind === "outdated" || status.kind === "missing" || status.kind === "failed";
}

export function badgeLabel(status: SectionStatus): string {
  switch (status.kind) {
    case "ready":
      return status.partial === null ? "Ready" : "Partial";
    case "outdated":
      return "Outdated — will re-run";
    case "missing":
      return "Not run — will run";
    case "needsBackend":
      return "Needs backend";
    case "running":
      return "Running…";
    case "failed":
      return "Failed";
  }
}
