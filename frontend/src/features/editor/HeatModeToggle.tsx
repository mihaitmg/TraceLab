/**
 * "Heat: Steps | Allocations": what the editor's line-decoration strip shows. Allocation
 * heat comes from a Memcheck audit of the code on screen; while there is none, the
 * Allocations choice is disabled and says why.
 */
import { cn } from "../../lib/cn";
import { editorStore, type HeatMode, useEditorRequests } from "../../session/editorStore";

const MODES: readonly { mode: HeatMode; label: string; title: string }[] = [
  { mode: "execution", label: "Steps", title: "Stops recorded on each line up to the current step" },
  { mode: "allocations", label: "Allocations", title: "Heap bytes the Memcheck audit charged to each line" },
];

export interface HeatModeToggleProps {
  allocationsAvailable: boolean;
  unavailableReason: string;
}

export function HeatModeToggle({ allocationsAvailable, unavailableReason }: HeatModeToggleProps) {
  const stored = useEditorRequests((s) => s.heatMode);
  const shown: HeatMode = allocationsAvailable ? stored : "execution";
  return (
    <div role="radiogroup" aria-label="Heat" className="flex items-center gap-0.5 rounded-md border border-slate-800 bg-slate-900/90 p-0.5 font-mono text-[10px] shadow-md backdrop-blur">
      <span className="px-1 text-slate-500">Heat</span>
      {MODES.map(({ mode, label, title }) => {
        const disabled = mode === "allocations" && !allocationsAvailable;
        return (
          <button
            key={mode}
            type="button"
            role="radio"
            aria-checked={shown === mode}
            disabled={disabled}
            title={disabled ? unavailableReason : title}
            onClick={() => {
              editorStore.getState().setHeatMode(mode);
            }}
            className={cn(
              "cursor-pointer rounded px-1.5 py-0.5 font-semibold transition-colors",
              shown === mode ? "bg-sky-600 text-white" : "text-slate-400 hover:bg-slate-800 hover:text-slate-200",
              "disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-transparent",
            )}
          >
            {label}
          </button>
        );
      })}
    </div>
  );
}
