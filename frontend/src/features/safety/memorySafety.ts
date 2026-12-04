/**
 * Real-time memory-safety diagnostics of one recorded stop, as view models.
 *
 * `memory_warnings` lists the use-after-free and out-of-bounds accesses of the line that
 * executed just before the stop (`warning.line`, not the stop's own line). Locals carry
 * `hazards`: dangling pointers, and values read from freed or out-of-bounds memory. Both
 * are proven by the backend; nothing here guesses. Use-after-free is an error (rose),
 * out-of-bounds a warning (amber), matching the Valgrind audit's colours.
 *
 * Like caller frames, the fields are newer than the rest of the snapshot: they are read
 * only through these helpers, where a missing field means "nothing unsafe".
 */
import type { ExecutionSnapshot, LocalHazard, MemoryWarning } from "../../api/contracts";
import { shortAddress } from "../../lib/format";

export type SafetyTone = "error" | "warning";

export interface SafetyMarker {
  line: number;
  tone: SafetyTone;
  messages: string[];
}

export interface HazardBadge {
  label: string;
  tone: SafetyTone;
  title: string;
}

const NO_WARNINGS: readonly MemoryWarning[] = [];

/** The unsafe accesses of the line executed just before `frame`; empty when there are none. */
export function memoryWarnings(frame: Pick<ExecutionSnapshot, "memory_warnings"> | null): readonly MemoryWarning[] {
  if (!frame) return NO_WARNINGS;
  return (frame as { memory_warnings?: readonly MemoryWarning[] | null }).memory_warnings ?? NO_WARNINGS;
}

export function warningTone(warning: Pick<MemoryWarning, "kind">): SafetyTone {
  return warning.kind === "use_after_free" ? "error" : "warning";
}

export function warningTitle(warning: Pick<MemoryWarning, "kind" | "access">): string {
  const kind = warning.kind === "use_after_free" ? "Use-after-free" : "Out-of-bounds";
  return `${kind} ${warning.access}`;
}

/** What the access touched: `freed block 0x405030 → stale`, `index 4 outside [0, 4)`. */
export function warningDetail(warning: MemoryWarning): string {
  const into = warning.target ? ` → ${warning.target}` : "";
  if (warning.kind === "use_after_free") {
    const block = warning.address ? `freed block ${shortAddress(warning.address)}` : "a freed block";
    const how = warning.freed_via === "tcache" ? " (released, found in the allocator's tcache)" : "";
    return `${block}${how}${into}`;
  }
  const bound = warning.length === null ? "" : ` outside [0, ${String(warning.length)})`;
  const index = warning.index === null ? "index" : `index ${String(warning.index)}`;
  return `${index}${bound}${into}`;
}

/** One sentence for hovers and screen readers. */
export function warningSentence(warning: MemoryWarning): string {
  return `${warningTitle(warning)} at line ${String(warning.line)} in ${warning.function}(): ${warning.expression} — ${warningDetail(warning)}`;
}

/** One gutter marker per source line; a use-after-free outranks an out-of-bounds access. */
export function safetyMarkers(warnings: readonly MemoryWarning[]): SafetyMarker[] {
  const byLine = new Map<number, SafetyMarker>();
  for (const warning of warnings) {
    const message = `${warningTitle(warning)}: ${warning.expression} — ${warningDetail(warning)}`;
    const marker = byLine.get(warning.line);
    if (marker) {
      marker.messages.push(message);
      if (warningTone(warning) === "error") marker.tone = "error";
    } else {
      byLine.set(warning.line, { line: warning.line, tone: warningTone(warning), messages: [message] });
    }
  }
  return [...byLine.values()].sort((a, b) => a.line - b.line);
}

/** The tag shown after a local's value. */
export function hazardBadge(name: string, hazard: LocalHazard): HazardBadge {
  const where = hazard.line === null ? "" : ` at line ${String(hazard.line)}`;
  const by = hazard.expression ? ` by ${hazard.expression}` : "";
  switch (hazard.kind) {
    case "dangling": {
      const block = hazard.address ? `freed block ${hazard.address}` : "a freed block";
      const how = hazard.freed_via === "tcache" ? " (released, found in the allocator's tcache)" : "";
      return { label: "[FREED]", tone: "error", title: `${name} is dangling: it still points to ${block}${how}` };
    }
    case "uaf_read":
      return { label: "⚠ UAF read", tone: "error", title: `${name} holds a value read from freed memory${by}${where}` };
    case "oob_read":
      return { label: "⚠ OOB read", tone: "warning", title: `${name} holds a value read out of bounds${by}${where}` };
  }
}
