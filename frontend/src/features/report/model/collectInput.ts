/** The live session, read once into a `ReportInput` (and the metadata a report states). */
import { IS_DEMO_MODE } from "../../../lib/demoMode";
import { auditStore } from "../../../session/auditStore";
import { profileStore } from "../../../session/profileStore";
import { traceStore } from "../../../session/traceStore";
import { workspaceStore } from "../../../session/workspaceStore";
import type { ReportInput, ReportMeta } from "./buildReport";
import { COMPILE_FLAGS, sha256Hex, TRACELAB_VERSION } from "./methodology";
import { hasTrace, traceFacts, tracePartial } from "./sectionStatus";

/**
 * `captured`: the program an export run was started for. Results are checked against it,
 * so an edit made while the analyses ran cannot mix two programs in one report.
 */
export function collectInput(captured?: { code: string; stdin: string }): ReportInput {
  const workspace = workspaceStore.getState();
  const trace = traceStore.getState();
  const audit = auditStore.getState();
  const profile = profileStore.getState();
  return {
    workspace: {
      code: captured?.code ?? workspace.code,
      stdin: captured?.stdin ?? workspace.stdin,
      sourceName: workspace.sourceName,
      presetId: workspace.presetId,
      window: workspace.window,
    },
    trace: hasTrace(traceFacts(trace)) ? { frames: trace.frames, terminal: trace.terminal, request: trace.lastRequest, partial: tracePartial(traceFacts(trace)) } : null,
    audit: audit.result && audit.source ? { result: audit.result, source: audit.source, durationMs: audit.durationMs } : null,
    profile: profile.result && profile.source ? { result: profile.result, source: profile.source, durationMs: profile.durationMs } : null,
    demo: IS_DEMO_MODE,
  };
}

export async function reportMeta(input: ReportInput, now: Date = new Date()): Promise<ReportMeta> {
  return {
    generatedAt: now.toISOString(),
    tracelabVersion: TRACELAB_VERSION,
    sourceSha256: await sha256Hex(input.workspace.code),
    compileFlags: COMPILE_FLAGS,
    sourceName: input.workspace.sourceName,
    demo: input.demo,
  };
}
