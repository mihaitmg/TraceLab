/**
 * Heap readout chip in the execution bar (see `heapReadout.ts`). It fills the slot
 * `ExecutionBar` reserves for it (a fixed width per breakpoint) and truncates instead of
 * growing, so a longer readout never resizes the timeline next to it; the tooltip carries
 * the full text.
 */
import { MemoryStick } from "lucide-react";
import { selectCurrentFrame, useTrace } from "../../session/traceStore";
import { heapReadout } from "./heapReadout";

export function HeapReadout() {
  const frame = useTrace(selectCurrentFrame);
  const terminal = useTrace((s) => s.terminal);
  const isLastFrame = useTrace((s) => s.frames.length > 0 && s.cursor === s.frames.length - 1);
  const view = heapReadout(frame, terminal, isLastFrame);
  if (!view) return null;
  const title = [view.text, view.leaked, view.statusDetail, view.exit].filter(Boolean).join("\n");
  return (
    <span
      role="status"
      aria-label="Heap usage"
      title={title}
      className="flex w-full min-w-0 items-center gap-1.5 overflow-hidden whitespace-nowrap rounded-md border border-line bg-canvas/60 px-2 py-0.5 font-mono text-[11px] text-slate-300"
    >
      <MemoryStick className="size-3.5 shrink-0 text-emerald-400" aria-hidden="true" />
      <span className="shrink-0">{view.text}</span>
      {view.leaked && <span className="min-w-0 truncate font-semibold text-orange-300">· {view.leaked}</span>}
      {view.status && <span className="shrink-0 text-amber-300/90">· {view.status}</span>}
      {view.exit && <span className="min-w-0 truncate text-slate-400">· {view.exit}</span>}
    </span>
  );
}
