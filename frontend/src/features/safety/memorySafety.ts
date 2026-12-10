/**
 * Real-time memory-safety diagnostics of one recorded stop, as view models.
 *
 * `memory_warnings` lists the use-after-free and out-of-bounds accesses and the leaks of
 * the line that executed just before the stop (`warning.line`, not the stop's own line).
 * Locals carry `hazards`: dangling pointers, and values read from freed or out-of-bounds
 * memory. All are proven by the backend; nothing here guesses. Use-after-free is an error
 * (rose), a leak is orange and out-of-bounds a warning (amber), matching the Valgrind
 * audit's colours.
 *
 * Like caller frames, the fields are newer than the rest of the snapshot: they are read
 * only through these helpers, where a missing field means "nothing unsafe".
 */
import type { ExecutionSnapshot, LocalHazard, MemoryWarning } from "../../api/contracts";
import { shortAddress, sourcePlace } from "../../lib/format";

export type SafetyTone = "error" | "warning" | "leak";
/** Locals' hazards are never leaks. */
export type HazardTone = Exclude<SafetyTone, "leak">;

/** Which tone a line's marker takes when several warnings share it. */
const TONE_RANK: Readonly<Record<SafetyTone, number>> = { error: 3, leak: 2, warning: 1 };

export interface SafetyMarker {
  line: number;
  tone: SafetyTone;
  messages: string[];
}

export interface HazardBadge {
  label: string;
  tone: HazardTone;
  title: string;
}

const NO_WARNINGS: readonly MemoryWarning[] = [];

/** The unsafe accesses of the line executed just before `frame`; empty when there are none. */
export function memoryWarnings(frame: Pick<ExecutionSnapshot, "memory_warnings"> | null): readonly MemoryWarning[] {
  if (!frame) return NO_WARNINGS;
  return (frame as { memory_warnings?: readonly MemoryWarning[] | null }).memory_warnings ?? NO_WARNINGS;
}

export function warningTone(warning: Pick<MemoryWarning, "kind">): SafetyTone {
  if (warning.kind === "use_after_free") return "error";
  return warning.kind === "leak" ? "leak" : "warning";
}

export function warningTitle(warning: Pick<MemoryWarning, "kind" | "access" | "leak_kind">): string {
  if (warning.kind === "leak") return warning.leak_kind === "indirect" ? "Memory leak (indirect)" : "Memory leak";
  const kind = warning.kind === "use_after_free" ? "Use-after-free" : "Out-of-bounds";
  return `${kind} ${warning.access ?? "access"}`;
}

/** Where the lost block came from, who held it last, and whether the loss was judged late. */
function leakDetail(warning: MemoryWarning, step?: number): string {
  const a = warning.allocation;
  const parts = [a ? `${String(a.size)} B allocated at ${sourcePlace(a.line, a.function)}` : "a tracked heap block"];
  if (warning.expression) parts.push(`last held by ${warning.expression}`);
  if (warning.leak_kind === "indirect") parts.push("reachable only from another lost block");
  const seen = warning.last_reachable_step;
  if (step !== undefined && seen !== null && seen < step - 1) parts.push(`last seen reachable at step ${String(seen)}`);
  return parts.join(" · ");
}

/**
 * What the access touched (`freed block 0x405030 → stale`, `index 4 outside [0, 4)`), or
 * for a leak where the block came from; `step` is the stop showing the warning.
 */
export function warningDetail(warning: MemoryWarning, step?: number): string {
  if (warning.kind === "leak") return leakDetail(warning, step);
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
export function warningSentence(warning: MemoryWarning, step?: number): string {
  return `${warningTitle(warning)} at line ${String(warning.line)} in ${warning.function}(): ${warning.expression} — ${warningDetail(warning, step)}`;
}

/** One gutter marker per source line: a use-after-free outranks a leak, which outranks an out-of-bounds access. */
export function safetyMarkers(warnings: readonly MemoryWarning[]): SafetyMarker[] {
  const byLine = new Map<number, SafetyMarker>();
  for (const warning of warnings) {
    const message = `${warningTitle(warning)}: ${warning.expression} — ${warningDetail(warning)}`;
    const marker = byLine.get(warning.line);
    if (marker) {
      marker.messages.push(message);
      const tone = warningTone(warning);
      if (TONE_RANK[tone] > TONE_RANK[marker.tone]) marker.tone = tone;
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
