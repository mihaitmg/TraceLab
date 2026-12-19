/**
 * The export dialog's state machine: configure → running (auto-run of missing analyses)
 * → done. Section statuses follow the live stores; the program is captured when the
 * export starts, and the report is built and delivered from that program only.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useShallow } from "zustand/react/shallow";
import { IS_DEMO_MODE } from "../../../lib/demoMode";
import { auditStore, useAudit } from "../../../session/auditStore";
import { profileStore, useProfile } from "../../../session/profileStore";
import { profileViewStore } from "../../../session/profileViewStore";
import { traceStore, useTrace } from "../../../session/traceStore";
import { useWorkspace, workspaceStore } from "../../../session/workspaceStore";
import { buildReport, type ReportFailure } from "../model/buildReport";
import { collectInput, reportMeta } from "../model/collectInput";
import { type AppendixId, type ExportFormat, type ProfileRunOptions, SECTION_IDS, type SectionId, type SectionStatus } from "../model/reportTypes";
import { needsRun, sectionStatus, traceFacts } from "../model/sectionStatus";
import { renderReport, type ReportFile } from "../format";
import { type Progress, runMissing, type StepId, type StepOutcome } from "../run/autoRun";
import { deliver, printHtml } from "../run/deliver";

export type Phase =
  | { kind: "configure" }
  | { kind: "running"; progress: Progress | null }
  | {
      kind: "done";
      outcomes: Partial<Record<StepId, StepOutcome>>;
      file: ReportFile | null;
      failures: ReportFailure[];
      error: string | null;
      /** Why the last "Print / Save PDF" click could not print the report. */
      printError: string | null;
    };

const RUNNABLE: readonly StepId[] = ["trace", "audit", "profile"];

function initialProfileOptions(): ProfileRunOptions {
  const { result, source } = profileStore.getState();
  const workspace = workspaceStore.getState();
  // A fresh profile keeps its own options, so it reads as ready rather than outdated.
  if (result && source?.code === workspace.code && source.stdin === workspace.stdin) return { simulateCache: result.cache !== null, bindNow: result.bind_now };
  const view = profileViewStore.getState();
  return { simulateCache: view.simulateCache, bindNow: view.bindNow };
}

const messageOf = (error: unknown): string => (error instanceof Error ? error.message : String(error));

function failuresOf(outcomes: Partial<Record<StepId, StepOutcome>>): ReportFailure[] {
  const failures: ReportFailure[] = [];
  for (const step of RUNNABLE) {
    const outcome = outcomes[step];
    if (outcome?.kind === "failed") failures.push({ section: step, title: outcome.title, detail: outcome.detail });
    if (outcome?.kind === "cancelled") failures.push({ section: step, title: "Cancelled", detail: "The run was cancelled before it finished." });
  }
  return failures;
}

export type Remainder = { kind: "available" } | { kind: "empty"; reason: string };

/**
 * After some steps did not finish, whether the sections that did can still be exported
 * (`null` when no step failed, the report was made, or making it failed).
 */
export function remainingExport(phase: Phase, sections: ReadonlySet<SectionId>, format: ExportFormat): Remainder | null {
  if (phase.kind !== "done" || phase.file !== null || phase.error !== null || phase.failures.length === 0) return null;
  const failed = new Set(phase.failures.map((f) => f.section));
  if (format === "sarif" && failed.has("audit")) return { kind: "empty", reason: "SARIF holds only the memory audit, which did not finish, so there is nothing to export." };
  if (![...sections].some((id) => !failed.has(id))) return { kind: "empty", reason: "None of the selected sections finished, so there is nothing to export." };
  return { kind: "available" };
}

export function useReportExport() {
  // Only what the section statuses read, so stepping, playback and stream flushes do not
  // re-render the dialog (a streaming trace still does, through its frame count).
  const workspace = useWorkspace(useShallow((s) => ({ code: s.code, stdin: s.stdin, window: s.window })));
  const trace = useTrace(useShallow((s) => ({ ...traceFacts(s), traceMode: s.traceMode, failure: s.failure })));
  const audit = useAudit(useShallow((s) => ({ status: s.status, result: s.result, source: s.source, failure: s.failure })));
  const profile = useProfile(useShallow((s) => ({ status: s.status, result: s.result, source: s.source, failure: s.failure })));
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

  // Reports are delivered only while the dialog is open, and one export runs at a time.
  const alive = useRef(true);
  const busy = useRef(false);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      controller.current?.abort();
    };
  }, []);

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
        if (!alive.current) return;
        setPhase({ kind: "done", outcomes, file, failures: data.failures, error: null, printError: null });
        await deliver(effectiveFormat, file);
      } catch (error) {
        if (alive.current) setPhase({ kind: "done", outcomes, file: null, failures, error: messageOf(error), printError: null });
      }
    },
    [sections, appendices, effectiveFormat],
  );

  const start = useCallback(() => {
    if (busy.current) return;
    busy.current = true;
    const release = () => {
      busy.current = false;
    };
    const { code, stdin, window } = workspaceStore.getState();
    captured.current = { code, stdin };
    if (steps.length === 0) {
      void exportReport({}).finally(release);
      return;
    }
    const abort = new AbortController();
    controller.current = abort;
    setPhase({ kind: "running", progress: null });
    void runMissing({ steps, code, stdin, window, profile: profileOptions }, { trace: traceStore, audit: auditStore, profile: profileStore, profileView: profileViewStore }, abort.signal, (progress) => {
      if (alive.current) setPhase({ kind: "running", progress });
    })
      .then(async (outcomes) => {
        controller.current = null;
        if (!alive.current) return;
        const failures = failuresOf(outcomes);
        // With every step through, export at once; otherwise let the user decide.
        if (failures.length === 0) await exportReport(outcomes);
        else setPhase({ kind: "done", outcomes, file: null, failures, error: null, printError: null });
      })
      .finally(release);
  }, [steps, profileOptions, exportReport]);

  const cancel = useCallback(() => {
    controller.current?.abort();
  }, []);

  const remainder = remainingExport(phase, sections, effectiveFormat);

  const exportRemaining = useCallback(() => {
    if (busy.current || phase.kind !== "done" || remainder?.kind !== "available") return;
    busy.current = true;
    void exportReport(phase.outcomes).finally(() => {
      busy.current = false;
    });
  }, [phase, remainder?.kind, exportReport]);

  /** A fresh click for the print dialog, when the browser refused one after an await. */
  const printAgain = useCallback(() => {
    if (busy.current || phase.kind !== "done" || !phase.file || typeof phase.file.body !== "string") return;
    busy.current = true; // one print dialog at a time, like one export
    const report = phase.file;
    const html = phase.file.body;
    const settle = (printError: string | null) => {
      if (alive.current) setPhase((current) => (current.kind === "done" && current.file === report ? { ...current, printError } : current));
    };
    settle(null); // the last failure no longer describes this attempt
    printHtml(html)
      .then(
        () => {
          settle(null);
        },
        (error: unknown) => {
          settle(messageOf(error));
        },
      )
      .finally(() => {
        busy.current = false;
      });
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
      // SARIF falls back to PDF without the audit: keep the format the dialog then shows,
      // so checking the audit again does not switch it back to SARIF unasked.
      if (id === "audit" && !on) setFormat((f) => (f === "sarif" ? "pdf" : f));
    },
    setAppendix: (id: AppendixId, on: boolean) => {
      setAppendices((s) => toggle(s, id, on));
    },
    setFormat,
    setProfileOptions,
    start,
    cancel,
    remainder,
    exportRemaining,
    printAgain,
  };
}

export type ReportExport = ReturnType<typeof useReportExport>;
