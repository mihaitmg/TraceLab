import { describe, expect, it } from "vitest";
import type { HeapStats } from "../../api/contracts";
import { HEAP_STRIP_HEIGHT, heapProfile } from "./heapProfile";

function stats(live: number, leaked = 0): HeapStats {
  return {
    live_bytes: live,
    live_blocks: live > 0 ? 1 : 0,
    total_allocated_bytes: live,
    total_allocs: 1,
    total_freed_bytes: 0,
    total_frees: 0,
    leaked_bytes: leaked,
    leaked_blocks: leaked > 0 ? 1 : 0,
    peak_bytes: live,
    untracked_blocks: 0,
    leak_check: "complete",
    lost_before_window_bytes: 0,
    lost_before_window_blocks: 0,
  };
}

describe("heapProfile", () => {
  it("draws a one-step recording as flat bands across the strip", () => {
    const profile = heapProfile([stats(64, 32)])!;
    expect(profile.live).toBe(`0,${String(HEAP_STRIP_HEIGHT)} 0,1.0 1000,1.0 1000,${String(HEAP_STRIP_HEIGHT)}`);
    expect(profile.leaked).toBe(`0,${String(HEAP_STRIP_HEIGHT)} 0,6.5 1000,6.5 1000,${String(HEAP_STRIP_HEIGHT)}`);
  });

  it("heapProfile scales to the recording peak and stacks leaked bytes", () => {
    const profile = heapProfile([stats(0), stats(32), stats(64, 16), stats(48, 16)]);
    expect(profile?.peakBytes).toBe(64);
    const live = profile!.live.split(" ");
    expect(live[0]).toBe(`0,${String(HEAP_STRIP_HEIGHT)}`);
    expect(live.at(-1)).toBe(`1000,${String(HEAP_STRIP_HEIGHT)}`);
    expect(live).toContain("666.7,1.0"); // the peak touches the top
    expect(live).toContain("333.3,6.5");
    const leaked = profile!.leaked.split(" ");
    expect(leaked).toContain("333.3,12.0"); // nothing leaked yet: on the baseline
    expect(leaked).toContain("666.7,9.3"); // 16 of 64 bytes, from the same baseline
  });

  it("heapProfile is null for upgraded v4 frames", () => {
    expect(heapProfile([null, null])).toBeNull();
    expect(heapProfile([])).toBeNull();
    expect(heapProfile([stats(0), null])).toBeNull();
  });

  it("profiles recordings longer than the engine's argument limit", () => {
    const series = Array.from({ length: 300_000 }, (_, i) => (i === 150_000 ? stats(4096, 64) : stats(8)));
    expect(heapProfile(series)?.peakBytes).toBe(4096);
  });

  it("downsamples by bucket peak and treats missing stats as zero", () => {
    const series = Array.from({ length: 4000 }, (_, i) => (i === 2001 ? stats(100) : i % 3 === 0 ? null : stats(1)));
    const profile = heapProfile(series, 100)!;
    expect(profile.live.split(" ").length).toBeLessThanOrEqual(102);
    expect(profile.live).toContain(",1.0");
  });
});
