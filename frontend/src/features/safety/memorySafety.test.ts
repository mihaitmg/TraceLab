import { describe, expect, it } from "vitest";
import type { LocalHazard, MemoryWarning } from "../../api/contracts";
import { snapshot } from "../../test/builders";
import { safetyFrame } from "../../test/safetyFixtures";
import { hazardBadge, memoryWarnings, safetyMarkers, warningDetail, warningSentence, warningTitle, warningTone } from "./memorySafety";

function warning(overrides: Partial<MemoryWarning> = {}): MemoryWarning {
  return {
    kind: "out_of_bounds",
    access: "read",
    line: 7,
    function: "main",
    expression: "scores[k]",
    pointer: "scores",
    address: null,
    freed_via: null,
    index: 4,
    length: 4,
    target: "total",
    allocation: null,
    leak_kind: null,
    last_reachable_step: null,
    ...overrides,
  };
}

function hazard(overrides: Partial<LocalHazard> = {}): LocalHazard {
  return { kind: "dangling", address: "0x405030", freed_via: "free", line: null, expression: null, ...overrides };
}

describe("memory warnings of leak_and_uaf.c", () => {
  it("reports nothing before or right after free(gone): nothing was read through it yet", () => {
    expect(memoryWarnings(safetyFrame("uaf_before_free"))).toEqual([]);
    expect(memoryWarnings(safetyFrame("uaf_after_free"))).toEqual([]);
  });

  it("reports the use-after-free read of int stale = gone->id; on the step after it ran", () => {
    const frame = safetyFrame("uaf_read");
    const [read] = memoryWarnings(frame);
    expect(memoryWarnings(frame)).toHaveLength(1);
    expect(read).toMatchObject({ kind: "use_after_free", access: "read", line: 19, expression: "gone->id", pointer: "gone", target: "stale", freed_via: "free" });
    expect(read?.address).toBe(frame.stack_frames.locals.gone);
    expect(frame.line).toBe(20); // the stop after the access
    expect(warningTitle(read!)).toBe("Use-after-free read");
    expect(warningDetail(read!)).toBe("freed block 0x405030 → stale");
    expect(warningSentence(read!)).toBe("Use-after-free read at line 19 in main(): gone->id — freed block 0x405030 → stale");
    expect(warningTone(read!)).toBe("error");
  });

  it("treats a snapshot without the field as having no warnings", () => {
    const old = structuredClone(snapshot(1)) as Partial<ReturnType<typeof snapshot>>;
    delete old.memory_warnings;
    expect(memoryWarnings(old as ReturnType<typeof snapshot>)).toEqual([]);
    expect(memoryWarnings(null)).toEqual([]);
  });
});

describe("warning text", () => {
  it("describes out-of-bounds reads and writes with the proven bound", () => {
    expect(warningTitle(warning())).toBe("Out-of-bounds read");
    expect(warningDetail(warning())).toBe("index 4 outside [0, 4) → total");
    expect(warningDetail(warning({ access: "write", expression: "slots[3]", index: 3, length: 3, target: null }))).toBe("index 3 outside [0, 3)");
    expect(warningTone(warning())).toBe("warning");
  });

  it("names blocks released by the allocator without an observed free()", () => {
    const tcache = warning({ kind: "use_after_free", access: "write", address: "0x4052a0", freed_via: "tcache", index: null, length: null, target: null });
    expect(warningTitle(tcache)).toBe("Use-after-free write");
    expect(warningDetail(tcache)).toBe("freed block 0x4052a0 (released, found in the allocator's tcache)");
  });
});

function leak(overrides: Partial<MemoryWarning> = {}): MemoryWarning {
  return warning({
    kind: "leak",
    access: null,
    line: 30,
    expression: "chain",
    pointer: "chain",
    address: "0x4052a0",
    index: null,
    length: null,
    target: null,
    allocation: { line: 13, function: "make_link", size: 16, step: 4 },
    leak_kind: "definite",
    last_reachable_step: 11,
    ...overrides,
  });
}

describe("leak warnings", () => {
  it("leak warnings use the leak tone and rank between use-after-free and out-of-bounds", () => {
    expect(warningTone(leak())).toBe("leak");
    const uaf = warning({ kind: "use_after_free", line: 30, expression: "p->v", address: "0x405010", index: null, length: null, target: null });
    expect(safetyMarkers([warning({ line: 30 }), leak()]).map((m) => m.tone)).toEqual(["leak"]);
    expect(safetyMarkers([leak(), uaf, warning({ line: 30 })]).map((m) => m.tone)).toEqual(["error"]);
    expect(safetyMarkers([leak({ line: 31 })])[0]?.tone).toBe("leak");
  });

  it("warningDetail describes a leak with its allocation and holder", () => {
    expect(warningTitle(leak())).toBe("Memory leak");
    expect(warningTitle(leak({ leak_kind: "indirect" }))).toBe("Memory leak (indirect)");
    expect(warningDetail(leak(), 12)).toBe("16 B allocated at line 13 in make_link() · last held by chain");
    expect(warningDetail(leak({ leak_kind: "indirect", expression: "chain->next" }), 12)).toBe(
      "16 B allocated at line 13 in make_link() · last held by chain->next · reachable only from another lost block",
    );
    expect(warningDetail(leak({ expression: "" }))).toBe("16 B allocated at line 13 in make_link()");
    expect(warningDetail(leak({ expression: "", allocation: { line: 0, function: "", size: 8, step: 2 } }))).toBe("8 B allocated at an unknown line");
  });

  it("leak detail mentions an unjudged window", () => {
    expect(warningDetail(leak({ last_reachable_step: 8 }), 12)).toBe("16 B allocated at line 13 in make_link() · last held by chain · last seen reachable at step 8");
    expect(warningDetail(leak({ last_reachable_step: 8 }))).not.toContain("last seen reachable");
    expect(warningDetail(leak({ last_reachable_step: null }), 12)).not.toContain("last seen reachable");
  });
});

describe("safety markers", () => {
  it("puts one marker on each offending line, a use-after-free outranking an out-of-bounds access", () => {
    const markers = safetyMarkers([
      warning({ line: 12 }),
      warning({ kind: "use_after_free", line: 9, expression: "p->v", address: "0x405010", index: null, length: null, target: null }),
      warning({ line: 9, expression: "a[i]" }),
    ]);
    expect(markers.map((m) => [m.line, m.tone, m.messages.length])).toEqual([
      [9, "error", 2],
      [12, "warning", 1],
    ]);
    expect(markers[0]?.messages[0]).toBe("Use-after-free read: p->v — freed block 0x405010");
  });

  it("marks the line that performed the access, not the stop's line", () => {
    expect(safetyMarkers(memoryWarnings(safetyFrame("oob_write")))).toEqual([
      { line: 18, tone: "warning", messages: ["Out-of-bounds write: slots[3] — index 3 outside [0, 3)"] },
    ]);
  });
});

describe("hazard badges", () => {
  it("tags a dangling pointer [FREED] and tainted values with the read that produced them", () => {
    expect(hazardBadge("gone", hazard())).toEqual({ label: "[FREED]", tone: "error", title: "gone is dangling: it still points to freed block 0x405030" });
    expect(hazardBadge("stale", hazard({ kind: "uaf_read", line: 19, expression: "gone->id" }))).toEqual({
      label: "⚠ UAF read",
      tone: "error",
      title: "stale holds a value read from freed memory by gone->id at line 19",
    });
    expect(hazardBadge("total", hazard({ kind: "oob_read", address: null, freed_via: null, line: 13, expression: "scores[k]" }))).toEqual({
      label: "⚠ OOB read",
      tone: "warning",
      title: "total holds a value read out of bounds by scores[k] at line 13",
    });
  });
});
