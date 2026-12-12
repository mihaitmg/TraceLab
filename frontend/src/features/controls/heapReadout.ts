/**
 * The heap readout chip of the current step: tracked live bytes, the recording's peak so
 * far, leaked bytes, why the leak check gave no verdict, and on the last step the heap
 * split at exit, with the part lost before a recording window. A recording made before heap stats existed says so instead.
 * A leak check without a verdict reads as a compact label inline (`status`); the full
 * explanation (`statusDetail`) goes to the chip's tooltip.
 */
import type { ExecutionSnapshot, HeapStats, TerminalEvent } from "../../api/contracts";
import { formatBytes, plural } from "../audit/auditModel";

export interface HeapReadoutView {
  text: string;
  leaked: string | null;
  status: string | null;
  statusDetail: string | null;
  exit: string | null;
}

interface LeakCheckStatus {
  label: string;
  detail: string;
}

const LEAK_CHECK_STATUS: Readonly<Record<HeapStats["leak_check"], LeakCheckStatus | null>> = {
  complete: null,
  truncated: { label: "truncated", detail: "Leak check paused: graph truncated" },
  inconclusive: { label: "inconclusive", detail: "Leak check inconclusive: some references cannot be inspected" },
  untracked: { label: "untracked", detail: "Leak check off: the allocation journal is incomplete" },
};

/** `· 32 B lost before the window` (included in the leaked bytes), or nothing. */
function lostBefore(heap: HeapStats): string {
  const bytes = (heap as { lost_before_window_bytes?: number }).lost_before_window_bytes ?? 0;
  return bytes > 0 ? ` · ${formatBytes(bytes)} lost before the window` : "";
}

export function heapReadout(frame: ExecutionSnapshot | null, terminal: TerminalEvent | null, isLastFrame: boolean): HeapReadoutView | null {
  if (!frame) return null;
  const heap = (frame as { heap?: HeapStats | null }).heap ?? null;
  if (!heap) return { text: "Heap not recorded (wire schema v4 recording)", leaked: null, status: null, statusDetail: null, exit: null };
  const leakCheck = LEAK_CHECK_STATUS[heap.leak_check];
  const report = isLastFrame && terminal?.event === "completed" ? terminal.heap_exit : null;
  return {
    text: `Heap ${formatBytes(heap.live_bytes)} in ${plural(heap.live_blocks, "block")} · peak ${formatBytes(heap.peak_bytes)}`,
    leaked: heap.leaked_bytes > 0 ? `leaked ${formatBytes(heap.leaked_bytes)}${lostBefore(heap)}` : null,
    status: leakCheck?.label ?? null,
    statusDetail: leakCheck?.detail ?? null,
    exit: report
      ? `At exit: ${formatBytes(report.still_reachable_bytes)} still reachable · ${formatBytes(report.possibly_lost_bytes)} possibly lost · ${formatBytes(report.lost_bytes)} lost`
      : null,
  };
}
