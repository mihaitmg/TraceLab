import { Lock, PencilLine } from "lucide-react";
import { IS_DEMO_MODE } from "../../lib/demoMode";
import { DEMO_EDIT_HINT } from "../demo/demoCopy";

export interface ReplayLockProps {
  /** A trace is being recorded: the source cannot change under it. */
  live: boolean;
  onEdit: () => void;
}

/**
 * Overlay on the editor while a trace is loaded: the source is locked to the replay, and
 * "Edit source" unlocks it by clearing the trace. The static demo only replays examples,
 * so there the button stays disabled and says why.
 */
export function ReplayLock({ live, onEdit }: ReplayLockProps) {
  const edit = (
    <button
      type="button"
      disabled={live || IS_DEMO_MODE}
      onClick={onEdit}
      className="pointer-events-auto flex cursor-pointer items-center gap-1 rounded-md border border-sky-600/60 bg-sky-950/90 px-2 py-1 text-[11px] font-semibold text-sky-200 hover:bg-sky-900 disabled:pointer-events-none disabled:opacity-40"
      title={IS_DEMO_MODE ? DEMO_EDIT_HINT : "Unlock the editor (clears the recorded trace)"}
    >
      <PencilLine className="size-3" /> Edit source
    </button>
  );
  return (
    <div className="pointer-events-none absolute right-3 top-2 z-10 flex items-center gap-2">
      <span className="flex items-center gap-1 rounded-md border border-slate-700 bg-slate-900/90 px-2 py-1 text-[11px] text-slate-400">
        <Lock className="size-3" /> Replay
      </span>
      {IS_DEMO_MODE ? (
        // A disabled button gets no pointer events; the wrapper carries the tooltip.
        <span className="pointer-events-auto" title={DEMO_EDIT_HINT}>
          {edit}
        </span>
      ) : (
        edit
      )}
    </div>
  );
}
