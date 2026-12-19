/**
 * The *Export report* dialog (loaded lazily with every formatter): pick the sections,
 * appendices and format, run what is missing, and save or print the report. Escape and
 * Cancel close it while idle; during a run, Cancel stops the run instead. Escape closes
 * an open help note first. Focus stays inside while it is open and returns to the
 * button that opened it.
 */
import { Loader2, X } from "lucide-react";
import { type ReactNode, useRef } from "react";
import { createPortal } from "react-dom";
import { InfoTip } from "../../../components/InfoTip";
import { LAYER } from "../../../components/layers";
import { useEscapeKey } from "../../../components/useDismiss";
import { useModalFocus } from "../../../components/useModalFocus";
import { cn } from "../../../lib/cn";
import { type AppendixId, type ExportFormat, SECTION_IDS, type SectionId } from "../model/reportTypes";
import { type StepId, type StepOutcome } from "../run/autoRun";
import { SECTION_LABELS } from "./copy";
import { SectionRow } from "./SectionRow";
import { type ReportExport, useReportExport } from "./useReportExport";

/** Each appendix with the sections it draws on: it is offered while one of them is selected. */
const APPENDICES: readonly { id: AppendixId; label: string; hint: string; from: readonly SectionId[] }[] = [
  { id: "fullTables", label: "Full function & line tables including libc", hint: "Every function Callgrind reported, library and start-up code included, and every costed line of your code.", from: ["profile"] },
  { id: "stackTraces", label: "Complete Memcheck stack traces", hint: "Each Memcheck record with its whole stack, and where the block was allocated or freed.", from: ["audit"] },
  { id: "rawLogs", label: "Raw program stdout/stderr & cleaned Valgrind logs", hint: "The program's output under each tool, and the Valgrind logs without their process-id prefixes.", from: ["trace", "audit", "profile"] },
];

const FORMATS: readonly { id: ExportFormat; label: string; hint: string }[] = [
  { id: "pdf", label: "PDF", hint: "Opens the print dialog on the report; choose Save as PDF." },
  { id: "html", label: "HTML", hint: "The same document as the PDF, as a standalone page." },
  { id: "latex", label: "LaTeX", hint: "A pdflatex article with booktabs tables, listings and \\tl… macros for the headline figures." },
  { id: "markdown", label: "Markdown", hint: "GitHub-flavoured Markdown, figures as tables." },
  { id: "csv", label: "CSV", hint: "A .zip of tidy CSV tables (one schema per file) for pandas, R, Excel or pgfplots." },
  { id: "json", label: "JSON", hint: "Every derived figure plus the raw audit and profile results." },
  { id: "sarif", label: "SARIF", hint: "SARIF 2.1.0 of the Memcheck findings, for code-scanning tools. Needs the Memory audit section." },
];

const STEP_NAMES: Readonly<Record<StepId, string>> = { trace: SECTION_LABELS.trace, audit: SECTION_LABELS.audit, profile: SECTION_LABELS.profile };

function outcomeText(outcome: StepOutcome): string {
  switch (outcome.kind) {
    case "ok":
      return outcome.partial ? `Partial — ${outcome.partial}` : "Done";
    case "failed":
      return `Failed — ${outcome.title}${outcome.detail ? `: ${outcome.detail}` : ""}`;
    case "cancelled":
      return "Cancelled";
    case "skipped":
      return "Skipped";
  }
}

function Fieldset({ legend, children }: { legend: string; children: ReactNode }) {
  return (
    <fieldset className="space-y-1.5">
      <legend className="mb-1.5 text-xs font-semibold tracking-wide text-slate-400 uppercase">{legend}</legend>
      {children}
    </fieldset>
  );
}

function Checkbox({ label, checked, onChange, hint, disabled = false }: { label: string; checked: boolean; onChange: (on: boolean) => void; hint: string; disabled?: boolean }) {
  return (
    <div className="flex items-center gap-2 text-sm">
      <label className={cn("flex items-center gap-2", disabled ? "cursor-not-allowed text-slate-500" : "cursor-pointer text-slate-200")}>
        <input
          type="checkbox"
          className="size-4 accent-sky-500"
          checked={checked}
          disabled={disabled}
          onChange={(e) => {
            onChange(e.target.checked);
          }}
        />
        {label}
      </label>
      <InfoTip label={`About ${label}`}>{hint}</InfoTip>
    </div>
  );
}

function Configure({ state }: { state: ReportExport }) {
  const { statuses, sections, profileOptions } = state;
  // Choices are fixed when the run starts (like the captured source), so they lock until it ends.
  return (
    <fieldset disabled={state.phase.kind === "running"} className="min-w-0 space-y-4">
      <Fieldset legend="Sections">
        <ul className="space-y-1.5">
          {SECTION_IDS.map((id) => (
            <SectionRow
              key={id}
              id={id}
              status={statuses[id]}
              checked={sections.has(id)}
              onChange={(on) => {
                state.setSection(id, on);
              }}
            >
              {id === "profile" && sections.has("profile") && statuses.profile.kind !== "needsBackend" && (
                <div className="mt-2 flex flex-wrap gap-x-5 gap-y-1 pl-6">
                  <Checkbox
                    label="Simulate cache"
                    checked={profileOptions.simulateCache}
                    hint="Run Callgrind's cache simulator for I1, D1 and LL miss figures (Simulated, for the geometry Callgrind reports). Slower."
                    onChange={(on) => {
                      state.setProfileOptions((o) => ({ ...o, simulateCache: on }));
                    }}
                  />
                  <Checkbox
                    label="Resolve symbols before main"
                    checked={profileOptions.bindNow}
                    hint="Run with LD_BIND_NOW=1, so the dynamic linker's lazy symbol lookups happen before main and are not charged to your first library calls."
                    onChange={(on) => {
                      state.setProfileOptions((o) => ({ ...o, bindNow: on }));
                    }}
                  />
                </div>
              )}
            </SectionRow>
          ))}
        </ul>
      </Fieldset>
      <Fieldset legend="Technical appendices">
        {APPENDICES.map((a) => {
          const offered = a.from.some((id) => sections.has(id));
          return (
            <Checkbox
              key={a.id}
              label={a.label}
              hint={a.hint}
              checked={offered && state.appendices.has(a.id)}
              disabled={!offered}
              onChange={(on) => {
                state.setAppendix(a.id, on);
              }}
            />
          );
        })}
      </Fieldset>
      <Fieldset legend="Format">
        <div role="radiogroup" aria-label="Format" className="flex flex-wrap gap-x-4 gap-y-1.5">
          {FORMATS.map((f) => {
            const disabled = f.id === "sarif" && !state.sarifAvailable;
            return (
              <div key={f.id} className="flex items-center gap-1 text-sm">
                <label className={cn("flex items-center gap-1.5", disabled ? "cursor-not-allowed text-slate-500" : "cursor-pointer text-slate-200")}>
                  <input
                    type="radio"
                    name="report-format"
                    className="accent-sky-500"
                    value={f.id}
                    checked={state.format === f.id}
                    disabled={disabled}
                    onChange={() => {
                      state.setFormat(f.id);
                    }}
                  />
                  {f.label}
                </label>
                <InfoTip label={`About ${f.label}`}>{disabled ? "Needs the Memory audit section." : f.hint}</InfoTip>
              </div>
            );
          })}
        </div>
      </Fieldset>
    </fieldset>
  );
}

function Done({ state }: { state: ReportExport }) {
  if (state.phase.kind !== "done") return null;
  const { outcomes, file, error, printError } = state.phase;
  const { remainder } = state;
  const steps = (Object.keys(outcomes) as StepId[]).filter((s) => outcomes[s] && outcomes[s].kind !== "skipped");
  return (
    <div className="space-y-3 text-sm">
      {steps.length > 0 && (
        <ul className="space-y-1">
          {steps.map((step) => {
            const outcome = outcomes[step];
            return outcome ? (
              <li key={step} className={cn(outcome.kind === "failed" ? "text-rose-300" : outcome.kind === "cancelled" ? "text-amber-300" : "text-slate-300")}>
                <span className="font-semibold">{STEP_NAMES[step]}:</span> {outcomeText(outcome)}
              </li>
            ) : null;
          })}
        </ul>
      )}
      {file && (
        <p className="text-emerald-300">
          {state.format === "pdf" ? "The print dialog was opened for the report. If it did not appear, use Print / Save PDF." : `Saved ${file.name}.`}
        </p>
      )}
      {remainder?.kind === "available" && <p className="text-slate-300">The sections that did not finish are left out; the rest can still be exported, labelled as such.</p>}
      {remainder?.kind === "empty" && <p className="text-slate-300">{remainder.reason}</p>}
      {error && <p role="alert" className="text-rose-300">Export failed: {error}</p>}
      {printError && <p role="alert" className="text-rose-300">Printing failed: {printError}</p>}
    </div>
  );
}

export default function ExportReportDialog({ onClose }: { onClose: () => void }) {
  const state = useReportExport();
  const { phase } = state;
  const running = phase.kind === "running";
  const dialogRef = useRef<HTMLDivElement>(null);
  useEscapeKey(!running, onClose);
  useModalFocus(dialogRef);

  return createPortal(
    <div style={{ zIndex: LAYER.modal }} className="fixed inset-0 flex items-center justify-center bg-black/60 p-4">
      <div ref={dialogRef} role="dialog" aria-modal="true" aria-labelledby="export-report-title" tabIndex={-1} className="flex max-h-[90vh] w-full max-w-xl flex-col rounded-lg border border-line-strong bg-panel shadow-2xl">
        <header className="flex items-center justify-between border-b border-line px-4 py-3">
          <h2 id="export-report-title" className="text-sm font-semibold text-slate-100">
            Export report
          </h2>
          <button type="button" aria-label="Close" title="Close" disabled={running} className="inline-flex size-7 cursor-pointer items-center justify-center rounded text-slate-400 hover:bg-slate-800 disabled:opacity-40" onClick={onClose}>
            <X className="size-4" />
          </button>
        </header>
        <div className="flex-1 overflow-y-auto px-4 py-3">{phase.kind === "done" ? <Done state={state} /> : <Configure state={state} />}</div>
        <footer className="flex items-center gap-2 border-t border-line px-4 py-3">
          <p aria-live="polite" className="flex flex-1 items-center gap-2 text-xs text-sky-300">
            {running && <Loader2 className="size-3.5 animate-spin" />}
            {running && (phase.progress?.label ?? "Starting…")}
          </p>
          <button
            type="button"
            className="h-8 cursor-pointer rounded-md border border-line-strong px-3 text-xs font-semibold text-slate-200 hover:bg-slate-800"
            onClick={running ? state.cancel : onClose}
          >
            {running ? "Cancel" : phase.kind === "done" ? "Close" : "Cancel"}
          </button>
          {phase.kind === "done" && phase.file && state.format === "pdf" && (
            <button type="button" className="h-8 cursor-pointer rounded-md border border-sky-500 bg-sky-600 px-3 text-xs font-semibold text-white hover:bg-sky-500" onClick={state.printAgain}>
              Print / Save PDF
            </button>
          )}
          {state.remainder?.kind === "available" && (
            <button type="button" className="h-8 cursor-pointer rounded-md border border-sky-500 bg-sky-600 px-3 text-xs font-semibold text-white hover:bg-sky-500" onClick={state.exportRemaining}>
              Export remaining sections
            </button>
          )}
          {phase.kind === "configure" && (
            <button
              type="button"
              disabled={!state.canStart}
              className="h-8 cursor-pointer rounded-md border border-sky-500 bg-sky-600 px-3 text-xs font-semibold text-white hover:bg-sky-500 disabled:pointer-events-none disabled:opacity-40"
              onClick={state.start}
            >
              {state.primaryLabel}
            </button>
          )}
        </footer>
      </div>
    </div>,
    document.body,
  );
}
