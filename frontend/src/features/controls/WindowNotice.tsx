/** Amber notice of a recording window whose start the program never reached. */
import { AlertTriangle } from "lucide-react";
import { useTrace } from "../../session/traceStore";
import { neverReachedNotice } from "./windowModel";

export function WindowNotice() {
  const terminal = useTrace((s) => s.terminal);
  const requested = useTrace((s) => s.lastRequest?.window ?? null);
  const notice = neverReachedNotice(terminal, requested);
  if (notice === null) return null;
  return (
    <div
      role="status"
      data-tone="warning"
      className="flex shrink-0 items-start gap-3 border-b border-amber-600/60 bg-amber-950/70 px-4 py-2.5"
    >
      <AlertTriangle
        className="mt-0.5 size-4 shrink-0 text-amber-300"
        aria-hidden="true"
      />
      <p className="text-xs text-amber-100">{notice}</p>
    </div>
  );
}
