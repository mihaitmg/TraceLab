/**
 * Test helpers: snapshots recorded from real `TraceEngine` runs of the `leak_and_uaf.c`
 * preset (before and after `free(gone)`, then after `int stale = gone->id;`) and of the
 * backend's `out_of_bounds.c` fixture (an out-of-bounds stack read and heap write).
 */
import type { ExecutionSnapshot } from "../api/contracts";
import recorded from "./fixtures/safetySnapshots.json";

export type SafetyFixture = "uaf_before_free" | "uaf_after_free" | "uaf_read" | "oob_read" | "oob_write";

const frames = recorded as unknown as Record<SafetyFixture, ExecutionSnapshot>;

export function safetyFrame(name: SafetyFixture): ExecutionSnapshot {
  return frames[name];
}
