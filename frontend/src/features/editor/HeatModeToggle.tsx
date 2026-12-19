/**
 * "Heat: Steps | Allocations | CPU": what the editor's line-decoration strip shows.
 * Allocation heat comes from a Memcheck audit and CPU heat from a Callgrind profile of
 * the code on screen; while there is none, the choice is disabled and says why. CPU heat
 * from a partial (timed-out) profile is marked as such.
 */
import { onRovingKeyDown, rovingTabIndex } from "../../components/rovingFocus";
import { cn } from "../../lib/cn";
import { editorStore, type HeatMode, type OptionalHeat, useEditorRequests } from "../../session/editorStore";

const MODES: readonly { mode: HeatMode; label: string; title: string }[] = [
  { mode: "execution", label: "Steps", title: "Stops recorded on each line up to the current step" },
  { mode: "allocations", label: "Allocations", title: "Heap bytes the Memcheck audit charged to each line" },
  { mode: "cpu", label: "CPU", title: "Instructions (Ir) Callgrind counted on each line" },
];

const PARTIAL_TITLE = " (partial profile: Callgrind stopped before the program ended)";

export interface HeatModeToggleProps {
  available: Readonly<Record<OptionalHeat, boolean>>;
  unavailableReason: Readonly<Record<OptionalHeat, string>>;
  /** The CPU heat comes from a partial profile. */
  cpuPartial: boolean;
  /** What the CPU heat measures (the profile's active metric); the default says `Ir`. */
  cpuTitle?: string;
}

export function HeatModeToggle({ available, unavailableReason, cpuPartial, cpuTitle }: HeatModeToggleProps) {
  const stored = useEditorRequests((s) => s.heatMode);
  const shown: HeatMode = stored === "execution" || available[stored] ? stored : "execution";
  return (
    <div role="radiogroup" aria-label="Heat" onKeyDown={onRovingKeyDown} className="flex items-center gap-0.5 rounded-md border border-slate-800 bg-slate-900/90 p-0.5 font-mono text-[10px] shadow-md backdrop-blur">
      <span className="px-1 text-slate-400">Heat</span>
      {MODES.map(({ mode, label, title: modeTitle }) => {
        const title = mode === "cpu" && cpuTitle ? cpuTitle : modeTitle;
        const disabled = mode !== "execution" && !available[mode];
        const partial = mode === "cpu" && cpuPartial && !disabled;
        return (
          <button
            key={mode}
            type="button"
            role="radio"
            aria-checked={shown === mode}
            tabIndex={rovingTabIndex(shown === mode)}
            aria-label={partial ? `${label} (partial profile)` : undefined}
            disabled={disabled}
            title={disabled ? unavailableReason[mode] : partial ? title + PARTIAL_TITLE : title}
            onClick={() => {
              editorStore.getState().setHeatMode(mode);
            }}
            className={cn(
              "cursor-pointer rounded px-1.5 py-0.5 font-semibold transition-colors",
              shown === mode ? "bg-sky-700 text-white" : "text-slate-400 hover:bg-slate-800 hover:text-slate-200",
              "disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-transparent",
            )}
          >
            {label}
            {partial && (
              <span aria-hidden className="ml-1 rounded bg-amber-500/25 px-1 text-amber-200">
                partial
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}
