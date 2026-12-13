/** One section of the export dialog: checkbox, name, status badge and its explanation. */
import type { ReactNode } from "react";
import { InfoTip } from "../../../components/InfoTip";
import { cn } from "../../../lib/cn";
import type { SectionId, SectionStatus } from "../model/reportTypes";
import { badgeLabel } from "../model/sectionStatus";
import { SECTION_LABELS } from "./copy";

const TONES: Readonly<Record<SectionStatus["kind"], string>> = {
  ready: "border-emerald-700/70 bg-emerald-950/60 text-emerald-300",
  outdated: "border-amber-700/70 bg-amber-950/50 text-amber-300",
  missing: "border-sky-800/70 bg-sky-950/50 text-sky-300",
  needsBackend: "border-slate-700 bg-slate-900 text-slate-400",
  running: "border-sky-700/70 bg-sky-950/60 text-sky-300",
  failed: "border-rose-700/70 bg-rose-950/60 text-rose-300",
};


const DESCRIPTIONS: Readonly<Record<SectionId, string>> = {
  source: "The C source with line numbers, its SHA-256, the compiler flags and how each analysis was run.",
  trace: "Heap over time, allocator statistics and recorded-stop coverage from the GDB trace, with the current trace mode and recording window.",
  audit: "Valgrind Memcheck: verdict, leak breakdown, errors by kind and allocation sites.",
  profile: "Valgrind Callgrind: instructions per function and per line; with Simulate cache, simulated cache misses for the geometry Callgrind reports.",
};

function statusNote(status: SectionStatus): string | null {
  switch (status.kind) {
    case "ready":
      return status.partial ? `Partial: ${status.partial}` : null;
    case "outdated":
      return `${status.reason} Exporting runs it again first.`;
    case "missing":
      return "Not run yet: exporting runs it first.";
    case "needsBackend":
      return "Needs the TraceLab backend; the static demo cannot run it.";
    case "running":
      return "Running now: the export waits for it.";
    case "failed":
      return `${status.title}: ${status.detail} Exporting tries it again.`;
  }
}

export function SectionRow({ id, status, checked, onChange, children }: { id: SectionId; status: SectionStatus; checked: boolean; onChange: (on: boolean) => void; children?: ReactNode }) {
  const disabled = status.kind === "needsBackend";
  const note = statusNote(status);
  const rerunsTrace = id === "trace" && (status.kind === "outdated" || status.kind === "missing" || status.kind === "failed");
  return (
    <li className="rounded-md border border-line bg-canvas/40 px-3 py-2">
      <div className="flex items-center gap-2">
        <label className={cn("flex flex-1 items-center gap-2 text-sm", disabled ? "cursor-not-allowed text-slate-500" : "cursor-pointer text-slate-100")}>
          <input
            type="checkbox"
            className="size-4 accent-sky-500"
            checked={checked && !disabled}
            disabled={disabled}
            onChange={(e) => {
              onChange(e.target.checked);
            }}
          />
          {SECTION_LABELS[id]}
        </label>
        {id !== "source" && (
          <span data-testid={`badge-${id}`} className={cn("rounded border px-1.5 py-0.5 text-[11px] font-semibold whitespace-nowrap", TONES[status.kind], status.kind === "ready" && status.partial && TONES.outdated)}>
            {badgeLabel(status)}
          </span>
        )}
        <InfoTip label={`About ${SECTION_LABELS[id]}`}>
          <p>{DESCRIPTIONS[id]}</p>
          {note && <p className="mt-1">{note}</p>}
          {rerunsTrace && <p className="mt-1">Running the trace replaces the loaded replay: the cursor returns to the first step, and an imported recording is replaced.</p>}
        </InfoTip>
      </div>
      {children}
    </li>
  );
}
