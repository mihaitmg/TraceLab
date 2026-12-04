/** Test helpers: array snapshots recorded from real `TraceEngine` runs over the presets. */
import type { ExecutionSnapshot } from "../api/contracts";
import recorded from "./fixtures/arraySnapshots.json";

export const arrayFrames = recorded as unknown as Record<string, ExecutionSnapshot>;

export function arrayFrame(name: string): ExecutionSnapshot {
  const frame = arrayFrames[name];
  if (!frame) throw new Error(`missing array fixture ${name}`);
  return frame;
}
