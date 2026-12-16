/**
 * The export dialog's state machine: configure → running (auto-run of missing analyses)
 * → done. Section statuses follow the live stores; the program is captured when the
 * export starts, and the report is built and delivered from that program only.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { IS_DEMO_MODE } from "../../../lib/demoMode";
import { auditStore, useAudit } from "../../../session/auditStore";
import { profileStore, useProfile } from "../../../session/profileStore";
import { profileViewStore } from "../../../session/profileViewStore";
import { traceStore, useTrace } from "../../../session/traceStore";
import { useWorkspace, workspaceStore } from "../../../session/workspaceStore";
import { buildReport, type ReportFailure } from "../model/buildReport";
import { collectInput, reportMeta } from "../model/collectInput";
import { type AppendixId, type ExportFormat, type ProfileRunOptions, SECTION_IDS, type SectionId, type SectionStatus } from "../model/reportTypes";
import { needsRun, sectionStatus } from "../model/sectionStatus";
import { renderReport, type ReportFile } from "../format";
import { type Progress, runMissing, type StepId, type StepOutcome } from "../run/autoRun";
import { deliver, printHtml } from "../run/deliver";

export type Phase =
  | { kind: "configure" }
  | { kind: "running"; progress: Progress | null }
  | { kind: "done"; outcomes: Partial<Record<StepId, StepOutcome>>; file: ReportFile | null; failures: ReportFailure[]; error: string | null };

const RUNNABLE: readonly StepId[] = ["trace", "audit", "profile"];

function initialProfileOptions(): ProfileRunOptions {
  const { result, source } = profileStore.getState();
  const workspace = workspaceStore.getState();
  // A fresh profile keeps its own options, so it reads as ready rather than outdated.
  if (result && source?.code === workspace.code && source.stdin === workspace.stdin) return { simulateCache: result.cache !== null, bindNow: result.bind_now };
  const view = profileViewStore.getState();
  return { simulateCache: view.simulateCache, bindNow: view.bindNow };
}

function failuresOf(outcomes: Partial<Record<StepId, StepOutcome>>): ReportFailure[] {
  const failures: ReportFailure[] = [];
  for (const step of RUNNABLE) {
    const outcome = outcomes[step];
    if (outcome?.kind === "failed") failures.push({ section: step, title: outcome.title, detail: outcome.detail });
    if (outcome?.kind === "cancelled") failures.push({ section: step, title: "Cancelled", detail: "The run was cancelled before it finished." });
  }
  return failures;
}

export function useReportExport() {
  const workspace = useWorkspace((s) => s);
  const trace = useTrace((s) => s);
  const audit = useAudit((s) => s);
  const profile = useProfile((s) => s);
  const [profileOptions, setProfileOptions] = useState<ProfileRunOptions>(initialProfileOptions);

  const statuses = useMemo(() => {
    const input = { demo: IS_DEMO_MODE, workspace, trace, audit, profile, profileOptions };
    return Object.fromEntries(SECTION_IDS.map((id) => [id, sectionStatus(id, input)])) as Record<SectionId, SectionStatus>;
  }, [workspace, trace, audit, profile, profileOptions]);

  const [sections, setSections] = useState<ReadonlySet<SectionId>>(() => new Set(SECTION_IDS.filter((id) => statuses[id].kind === "ready")));
  const [appendices, setAppendices] = useState<ReadonlySet<AppendixId>>(new Set());
  const [format, setFormat] = useState<ExportFormat>("pdf");
  const [phase, setPhase] = useState<Phase>({ kind: "configure" });
  const controller = useRef<AbortController | null>(null);
  const captured = useRef<{ code: string; stdin: string } | null>(null);

  useEffect(() => () => controller.current?.abort(), []);

  const toggle = <T,>(set: ReadonlySet<T>, item: T, on: boolean): ReadonlySet<T> => {
    const next = new Set(set);
    if (on) next.add(item);
    else next.delete(item);
    return next;
  };

  const steps = RUNNABLE.filter((id) => sections.has(id) && (needsRun(statuses[id]) || statuses[id].kind === "running"));
  const sarifAvailable = sections.has("audit") && statuses.audit.kind !== "needsBackend";
  const effectiveFormat: ExportFormat = format === "sarif" && !sarifAvailable ? "pdf" : format;

  const exportReport = useCallback(
    async (outcomes: Partial<Record<StepId, StepOutcome>>) => {
      const failures = failuresOf(outcomes);
      try {
        const input = collectInput(captured.current ?? undefined);
        const data = buildReport(input, { sections, appendices }, await reportMeta(input), failures);
        const raw = { ...(data.audit && input.audit ? { audit: input.audit.result } : {}), ...(data.profile && input.profile ? { profile: input.profile.result } : {}) };
        const file = renderReport(effectiveFormat, data, raw);
        setPhase({ kind: "done", outcomes, file, failures: data.failures, error: null });
        await deliver(effectiveFormat, file);
      } catch (error) {
        setPhase({ kind: "done", outcomes, file: null, failures, error: error instanceof Error ? error.message : String(error) });
      }
    },
    [sections, appendices, effectiveFormat],
  );

  const start = useCallback(() => {
    const { code, stdin, window } = workspaceStore.getState();
    captured.current = { code, stdin };
    if (steps.length === 0) {
      void exportReport({});
      return;
    }
    const abort = new AbortController();
    controller.current = abort;
    setPhase({ kind: "running", progress: null });
    void runMissing({ steps, code, stdin, window, profile: profileOptions }, { trace: traceStore, audit: auditStore, profile: profileStore, profileView: profileViewStore }, abort.signal, (progress) => {
      setPhase({ kind: "running", progress });
    }).then((outcomes) => {
      controller.current = null;
      const failures = failuresOf(outcomes);
      // With every step through, export at once; otherwise let the user decide.
      if (failures.length === 0) void exportReport(outcomes);
      else setPhase({ kind: "done", outcomes, file: null, failures, error: null });
    });
  }, [steps, profileOptions, exportReport]);

  const cancel = useCallback(() => {
    controller.current?.abort();
  }, []);

  const exportRemaining = useCallback(() => {
    if (phase.kind === "done") void exportReport(phase.outcomes);
  }, [phase, exportReport]);

  /** A fresh click for the print dialog, when the browser refused one after an await. */
  const printAgain = useCallback(() => {
    if (phase.kind === "done" && phase.file && typeof phase.file.body === "string") void printHtml(phase.file.body);
  }, [phase]);

  return {
    phase,
    statuses,
    sections,
    appendices,
    format: effectiveFormat,
    profileOptions,
    sarifAvailable,
    primaryLabel: steps.some((id) => statuses[id].kind !== "running") ? ("Run missing & Export" as const) : ("Export" as const),
    canStart: sections.size > 0 && phase.kind !== "running",
    setSection: (id: SectionId, on: boolean) => {
      setSections((s) => toggle(s, id, on));
    },
    setAppendix: (id: AppendixId, on: boolean) => {
      setAppendices((s) => toggle(s, id, on));
    },
    setFormat,
    setProfileOptions,
    start,
    cancel,
    exportRemaining,
    printAgain,
    reset: () => {
      setPhase({ kind: "configure" });
    },
  };
}

export type ReportExport = ReturnType<typeof useReportExport>;
