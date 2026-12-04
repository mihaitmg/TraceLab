import { describe, expect, it } from "vitest";
import type { ArraySnapshot, CallerFrame } from "../api/contracts";
import { arrayFrame } from "../test/arrayFixtures";
import { snapshot, withoutCallerFields } from "../test/builders";
import { arrayDepth, frameScopes, inspectedDepth, leafDepth, previousLocals, retainSelection, scopeAt } from "./frames";

/** `main → quick_sort → partition → swap`, recorded while `swap()` runs. */
const inSwap = () => arrayFrame("quicksort_swap_before");

function caller(depth: number, fn: string, line: number | null, locals: CallerFrame["locals"] = {}): CallerFrame {
  return { depth, function: fn, line, locals, hazards: {} };
}

describe("frame scopes", () => {
  it("lists every frame innermost first, each caller stopped at its call site", () => {
    const frame = inSwap();
    const scopes = frameScopes(frame);
    expect(scopes.map((s) => [s.depth, s.func, s.line, s.isLeaf])).toEqual([
      [3, "swap", 6, true],
      [2, "partition", 16, false],
      [1, "quick_sort", 25, false],
      [0, "main", 33, false],
    ]);
    expect(scopes[0]?.locals).toBe(frame.stack_frames.locals);
    expect(scopes[1]?.locals).toEqual({ arr: "0x7fffffffd7d0", low: 0, high: 7, pivot: 19, i: 0, j: 3 });
    expect(leafDepth(frame)).toBe(3);
  });

  it("matches a caller by depth and function, whatever its position in the list", () => {
    const frame = snapshot(1, {
      call_stack: ["main", "walk", "walk"],
      stack_frames: { locals: { n: 0 }, hazards: {}, callers: [caller(1, "walk", 7, { n: 1 }), caller(0, "main", 3, { total: 2 })] },
    });
    expect(scopeAt(frame, 1)).toEqual({ depth: 1, func: "walk", line: 7, locals: { n: 1 }, hazards: {}, isLeaf: false });
    expect(scopeAt(frame, 0)).toMatchObject({ func: "main", line: 3, locals: { total: 2 } });
  });

  it("keeps a caller the backend sent no scope for, without a line or locals", () => {
    const frame = snapshot(1, { call_stack: ["main", "helper", "leaf"], stack_frames: { locals: {}, hazards: {}, callers: [caller(0, "other", 4, { x: 1 })] } });
    expect(scopeAt(frame, 1)).toEqual({ depth: 1, func: "helper", line: null, locals: {}, hazards: {}, isLeaf: false });
    // A caller entry naming another function at that depth is not this frame's scope.
    expect(scopeAt(frame, 0)).toEqual({ depth: 0, func: "main", line: null, locals: {}, hazards: {}, isLeaf: false });
  });

  it("carries each frame's own hazards, and none when a snapshot predates them", () => {
    const dangling = { kind: "dangling" as const, address: "0x405030", freed_via: "free" as const, line: null, expression: null };
    const tainted = { kind: "uaf_read" as const, address: "0x405030", freed_via: "free" as const, line: 19, expression: "gone->id" };
    const frame = snapshot(2, {
      call_stack: ["main", "walk"],
      stack_frames: { locals: { stale: 1029 }, hazards: { stale: tainted }, callers: [{ ...caller(0, "main", 9, { gone: "0x405030" }), hazards: { gone: dangling } }] },
    });
    expect(scopeAt(frame, 1)?.hazards).toEqual({ stale: tainted });
    expect(scopeAt(frame, 0)?.hazards).toEqual({ gone: dangling });

    const old = structuredClone(frame) as unknown as { stack_frames: { hazards?: unknown; callers: { hazards?: unknown }[] } };
    delete old.stack_frames.hazards;
    delete old.stack_frames.callers[0]?.hazards;
    const legacy = old as unknown as typeof frame;
    expect(scopeAt(legacy, 1)?.hazards).toEqual({});
    expect(scopeAt(legacy, 0)?.hazards).toEqual({});
  });

  it("has no scope outside the call stack", () => {
    expect(scopeAt(inSwap(), 4)).toBeNull();
    expect(scopeAt(inSwap(), -1)).toBeNull();
  });
});

describe("frame selection", () => {
  const partition = { depth: 2, func: "partition" };

  it("keeps a picked caller while it is suspended and inspects it", () => {
    expect(retainSelection(partition, inSwap())).toBe(partition);
    expect(inspectedDepth(partition, inSwap())).toBe(2);
    expect(inspectedDepth(null, inSwap())).toBe(3);
  });

  it("lapses once the caller is the leaf again, has returned, or another function holds its depth", () => {
    expect(retainSelection(partition, arrayFrame("quicksort_pivot"))).toBeNull();
    expect(retainSelection(partition, snapshot(1, { call_stack: ["main", "quick_sort"] }))).toBeNull();
    expect(retainSelection(partition, snapshot(1, { call_stack: ["main", "quick_sort", "quick_sort", "partition"] }))).toBeNull();
    expect(retainSelection(partition, null)).toBeNull();
    expect(retainSelection(null, inSwap())).toBeNull();
  });
});

describe("previous locals", () => {
  it("diffs every frame against the same activation one stop earlier", () => {
    const before = arrayFrame("quicksort_swap_before");
    const after = arrayFrame("quicksort_swap_after");
    expect(previousLocals(after, before, 3)).toBe(before.stack_frames.locals);
    expect(previousLocals(after, before, 2)).toEqual(scopeAt(before, 2)?.locals);
    expect(previousLocals(after, null, 3)).toBeNull();
  });

  it("follows a caller across the call that suspended it; the callee is new", () => {
    const previous = snapshot(1, { call_stack: ["main", "partition"], stack_frames: { locals: { i: 0, j: 2 }, hazards: {}, callers: [caller(0, "main", 30)] } });
    const now = snapshot(2, {
      call_stack: ["main", "partition", "swap"],
      stack_frames: { locals: { t: 5 }, hazards: {}, callers: [caller(0, "main", 30), caller(1, "partition", 16, { i: 1, j: 2 })] },
    });
    expect(previousLocals(now, previous, 1)).toEqual({ i: 0, j: 2 });
    expect(previousLocals(now, previous, 2)).toBeNull();
  });

  it("treats a frame reached through another call chain as a new activation", () => {
    const previous = snapshot(1, { call_stack: ["main", "left", "visit"], stack_frames: { locals: { n: 1 }, hazards: {}, callers: [] } });
    const now = snapshot(2, { call_stack: ["main", "right", "visit"], stack_frames: { locals: { n: 1 }, hazards: {}, callers: [] } });
    expect(previousLocals(now, previous, 2)).toBeNull();
    expect(previousLocals(now, previous, 0)).toEqual({});
  });
});

describe("snapshots without the caller-frame fields", () => {
  const legacy = () => withoutCallerFields(inSwap());

  it("lists every frame, with unknown caller scopes instead of a crash", () => {
    const frame = legacy();
    expect(frame.stack_frames).not.toHaveProperty("callers");
    expect(frameScopes(frame).map((s) => [s.func, s.line, s.locals, s.isLeaf])).toEqual([
      ["swap", 6, frame.stack_frames.locals, true],
      ["partition", null, {}, false],
      ["quick_sort", null, {}, false],
      ["main", null, {}, false],
    ]);
    expect(previousLocals(frame, legacy(), 2)).toEqual({});
  });

  it("treats an array without a frame_depth as owned by the leaf frame", () => {
    const frame = legacy();
    expect(frame.arrays.map((a) => arrayDepth(a, frame))).toEqual([3, 3]);
    expect(arrayDepth({ frame_depth: null } as unknown as ArraySnapshot, frame)).toBe(3);
  });
});

describe("array ownership", () => {
  it("places each array in the frame that holds it, clamped to the stop's stack", () => {
    const frame = inSwap();
    expect(frame.arrays.map((a) => [a.name, arrayDepth(a, frame)])).toEqual([
      ["data", 0],
      ["arr", 2],
    ]);
    expect(arrayDepth({ frame_depth: 9 }, frame)).toBe(3);
    expect(arrayDepth({ frame_depth: -1 }, frame)).toBe(0);
  });
});
