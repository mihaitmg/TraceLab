import { describe, expect, it } from "vitest";
import type { HeapStats } from "../../api/contracts";
import { completed, snapshot } from "../../test/builders";
import { heapReadout } from "./heapReadout";

function frame(overrides: Partial<HeapStats> = {}) {
  const base = snapshot(3);
  return snapshot(3, { heap: { ...base.heap!, live_bytes: 112, live_blocks: 4, peak_bytes: 128, ...overrides } });
}

describe("heapReadout", () => {
  it("heapReadout formats live, peak and leaked bytes", () => {
    expect(heapReadout(frame(), null, false)).toEqual({ text: "Heap 112 B in 4 blocks · peak 128 B", leaked: null, status: null, statusDetail: null, exit: null });
    expect(heapReadout(frame({ live_blocks: 1, live_bytes: 16, leaked_bytes: 32, leaked_blocks: 2 }), null, false)).toMatchObject({
      text: "Heap 16 B in 1 block · peak 128 B",
      leaked: "leaked 32 B",
    });
    expect(heapReadout(null, null, false)).toBeNull();
  });

  it("heapReadout labels each leak_check state compactly and explains it in full", () => {
    expect(heapReadout(frame({ leak_check: "truncated" }), null, false)).toMatchObject({ status: "truncated", statusDetail: "Leak check paused: graph truncated" });
    expect(heapReadout(frame({ leak_check: "inconclusive" }), null, false)).toMatchObject({
      status: "inconclusive",
      statusDetail: "Leak check inconclusive: some references cannot be inspected",
    });
    expect(heapReadout(frame({ leak_check: "untracked" }), null, false)).toMatchObject({ status: "untracked", statusDetail: "Leak check off: the allocation journal is incomplete" });
    expect(heapReadout(frame({ leak_check: "complete" }), null, false)).toMatchObject({ status: null, statusDetail: null });
  });

  it("heapReadout says the heap was not recorded for an upgraded v4 frame", () => {
    expect(heapReadout(snapshot(3, { heap: null }), null, true)).toEqual({ text: "Heap not recorded (wire schema v4 recording)", leaked: null, status: null, statusDetail: null, exit: null });
  });

  it("heapReadout adds the exit split on the last frame", () => {
    const end = completed(4, {
      heap_exit: {
        still_reachable_bytes: 16,
        still_reachable_blocks: 1,
        possibly_lost_bytes: 64,
        possibly_lost_blocks: 1,
        lost_bytes: 32,
        lost_blocks: 2,
        blocks: [],
      },
    });
    expect(heapReadout(frame(), end, true)?.exit).toBe("At exit: 16 B still reachable · 64 B possibly lost · 32 B lost");
    expect(heapReadout(frame(), end, false)?.exit).toBeNull();
    expect(heapReadout(frame(), completed(4), true)?.exit).toBeNull();
  });
  it("adds the bytes lost before a recording window to the leaked part", () => {
    const view = heapReadout(frame({ leaked_bytes: 48, leaked_blocks: 2, lost_before_window_bytes: 32, lost_before_window_blocks: 1 }), null, false);
    expect(view?.leaked).toBe("leaked 48 B · 32 B lost before the window");
  });
});
