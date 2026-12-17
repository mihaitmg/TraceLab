import { describe, expect, it } from "vitest";
import { auditResponse, diagnostic } from "../../test/auditFixtures";
import {
  allocationHeat,
  auditPartial,
  auditIssueCount,
  categorize,
  editorMarkers,
  errorCount,
  formatBytes,
  heapBalance,
  heapSiteRows,
  kindLabel,
  leakCategories,
  leakRecordCount,
  lostBytes,
  plural,
  userLocation,
  verdictOf,
} from "./auditModel";

describe("formatting", () => {
  it("groups digits and pluralises", () => {
    expect(formatBytes(4224)).toBe("4,224 B");
    expect(plural(1, "block")).toBe("1 block");
    expect(plural(2, "block")).toBe("2 blocks");
  });

  it("labels Memcheck kinds, including unknown ones", () => {
    expect(kindLabel("InvalidWrite")).toBe("Invalid write");
    expect(kindLabel("Leak_DefinitelyLost")).toBe("Definitely lost");
    expect(kindLabel("SomeNewKind")).toBe("Some new kind");
    expect(kindLabel("Leak_FutureKind")).toBe("Future kind");
  });
});

describe("auditPartial", () => {
  it("says why a timed-out or cut-off audit covers only part of the run", () => {
    expect(auditPartial({ ...auditResponse("clean"), status: "timeout", detail: "Valgrind exceeded 20s." })).toBe("Valgrind exceeded 20s.");
    expect(auditPartial({ ...auditResponse("clean"), is_clean: false, detail: "The Memcheck report was cut off; only the diagnostics read are shown." })).toBe("The Memcheck report was cut off; only the diagnostics read are shown.");
  });

  it("is null for a whole audit, clean or not", () => {
    expect(auditPartial(auditResponse("clean"))).toBeNull();
    expect(auditPartial(auditResponse("categories"))).toBeNull();
  });
});

describe("verdict", () => {
  it("passes a program that freed everything", () => {
    const clean = auditResponse("clean");
    clean.heap_summary = { ...clean.heap_summary, total_allocs: 2, total_frees: 2, total_bytes_allocated: 32 };
    const verdict = verdictOf(clean);
    expect(verdict).toMatchObject({ tone: "clean", title: "No memory errors or leaks" });
    expect(verdict.detail).toContain("All 2 allocations were freed.");
    expect(verdict.detail).toContain("exited with code 0");
  });

  it("says when a clean program allocated nothing", () => {
    expect(verdictOf(auditResponse("clean")).detail).toBe("The program made no heap allocations. The program exited with code 0.");
  });

  it("summarises errors, lost and still reachable bytes", () => {
    const verdict = verdictOf(auditResponse("categories"));
    expect(verdict.tone).toBe("issues");
    expect(verdict.title).toBe("1 memory error · 96 B leaked · 16 B still reachable");
  });

  it("explains compile errors, timeouts, internal failures and signals", () => {
    expect(verdictOf(auditResponse("compile_error"))).toMatchObject({ tone: "failed", title: "Compilation failed" });
    const timeout = { ...auditResponse("clean"), status: "timeout" as const, detail: "Valgrind exceeded 20s." };
    expect(verdictOf(timeout)).toEqual({ tone: "warning", title: "Audit timed out", detail: "Valgrind exceeded 20s." });
    expect(verdictOf({ ...auditResponse("clean"), status: "error", detail: null }).tone).toBe("failed");
    const crashed = { ...auditResponse("leak_and_uaf"), signal: "SIGSEGV", exit_code: null };
    expect(verdictOf(crashed).detail).toBe("The program was killed by SIGSEGV.");
  });

  it("says why a completed report that found nothing is not clean", () => {
    const cut = { ...auditResponse("clean"), is_clean: false, detail: "The Memcheck report was cut off; only the diagnostics read are shown." };
    expect(verdictOf(cut)).toEqual({
      tone: "warning",
      title: "0 memory errors",
      detail: "The Memcheck report was cut off; only the diagnostics read are shown. The program exited with code 0.",
    });
  });

  it("keeps the issues tone for a cut report with findings, and says it was cut", () => {
    const cut = { ...auditResponse("categories"), detail: "The Memcheck report was cut off." };
    const verdict = verdictOf(cut);
    expect(verdict.tone).toBe("issues");
    expect(verdict.detail).toBe("The Memcheck report was cut off. The program exited with code 0.");
  });
});

describe("summary", () => {
  it("lists the four leak categories with bytes and blocks", () => {
    const categories = leakCategories(auditResponse("categories").leak_summary);
    expect(categories.map((c) => [c.key, c.bytes, c.blocks])).toEqual([
      ["definitely", 16, 1],
      ["indirectly", 16, 1],
      ["possibly", 64, 1],
      ["reachable", 16, 1],
    ]);
    expect(lostBytes(auditResponse("categories").leak_summary)).toBe(96);
  });

  it("balances allocations against frees", () => {
    expect(heapBalance(auditResponse("categories"))).toEqual({
      allocs: 6,
      frees: 2,
      unfreed: 4,
      freedPercent: 33,
      bytesAllocated: 4224,
      inUseBytes: 112,
      inUseBlocks: 4,
    });
    expect(heapBalance({ heap_summary: { ...auditResponse("clean").heap_summary, total_allocs: 0, total_frees: 0 } }).freedPercent).toBe(100);
  });

  it("counts memory errors by occurrence and leak records separately", () => {
    const errors = auditResponse("categories").errors;
    expect(errorCount(errors)).toBe(1);
    expect(leakRecordCount(errors)).toBe(4);
    expect(errorCount([diagnostic({ occurrences: 3 }), diagnostic({ kind: "Leak_DefinitelyLost" })])).toBe(3);
  });
});

describe("categories", () => {
  it("groups diagnostics by category, most severe first", () => {
    const groups = categorize(auditResponse("categories").errors);
    expect(groups.map((g) => [g.key, g.diagnostics.map((d) => d.kind)])).toEqual([
      ["access", ["InvalidWrite"]],
      ["leak-definite", ["Leak_DefinitelyLost"]],
      ["leak-indirect", ["Leak_IndirectlyLost"]],
      ["leak-possible", ["Leak_PossiblyLost"]],
      ["leak-reachable", ["Leak_StillReachable"]],
    ]);
  });

  it("keeps unknown kinds: errors before leaks, leaks last", () => {
    const groups = categorize([
      diagnostic({ id: "a", kind: "Leak_Mystery" }),
      diagnostic({ id: "b", kind: "Overlap" }),
      diagnostic({ id: "c", kind: "InvalidFree" }),
      diagnostic({ id: "d", kind: "UninitCondition" }),
    ]);
    expect(groups.map((g) => g.key)).toEqual(["free", "uninit", "other", "leak-other"]);
  });

  it("returns nothing for a clean report", () => {
    expect(categorize(auditResponse("clean").errors)).toEqual([]);
  });
});

describe("source locations", () => {
  it("uses the diagnostic's own user location", () => {
    const leak = auditResponse("categories").errors.find((e) => e.kind === "Leak_PossiblyLost")!;
    expect(userLocation(leak)).toEqual({ file: "target.c", line: 24, fn: "main" });
  });

  it("falls back to the first user frame", () => {
    const d = diagnostic({
      file: "",
      line: 0,
      function: "",
      stack: [
        { ip: "0x1", fn: "free", file: "vg_replace_malloc.c", line: 900, is_user_code: false },
        { ip: "0x2", fn: "drop", file: "target.c", line: 31, is_user_code: true },
      ],
    });
    expect(userLocation(d)).toEqual({ file: "target.c", line: 31, fn: "drop" });
    expect(userLocation(diagnostic({ file: "", line: 0, stack: [] }))).toBeNull();
  });

  it("marks each source line once, errors outranking leaks", () => {
    const markers = editorMarkers([
      diagnostic({ kind: "Leak_DefinitelyLost", what: "16 bytes lost", line: 13 }),
      diagnostic({ kind: "InvalidWrite", what: "Invalid write of size 4", line: 13 }),
      diagnostic({ kind: "Leak_StillReachable", what: "8 bytes reachable", line: 4 }),
    ]);
    expect(markers).toEqual([
      { line: 4, severity: "warning", messages: ["Still reachable: 8 bytes reachable"] },
      { line: 13, severity: "error", messages: ["Definitely lost: 16 bytes lost", "Invalid write: Invalid write of size 4"] },
    ]);
  });

  it("marks the lines of a real report", () => {
    expect(editorMarkers(auditResponse("leak_and_uaf").errors).map((m) => [m.line, m.severity])).toEqual([
      [10, "warning"],
      [17, "error"],
    ]);
  });
});

describe("heapSiteRows", () => {
  it("heapSiteRows formats bytes, blocks, freed and in use at exit", () => {
    const rows = heapSiteRows(auditResponse("categories").heap_sites);
    const byLine = new Map(rows.map((row) => [row.line, row]));
    expect(byLine.get(13)).toEqual({
      key: "target.c:13",
      line: 13,
      file: "target.c",
      fn: "make_link",
      allocs: "3",
      allocated: "48 B",
      freed: "—",
      inUseAtExit: "48 B (3 blocks)",
      callees: "malloc",
    });
    expect(byLine.get(36)).toMatchObject({ allocs: "0", allocated: "0 B", freed: "16 B (1 block)", inUseAtExit: "—", callees: "free" });
    expect(byLine.get(38)).toMatchObject({ allocated: "4,096 B", inUseAtExit: "—", callees: "printf" });
  });

  it("keeps the backend order", () => {
    const sites = auditResponse("categories").heap_sites;
    expect(heapSiteRows(sites).map((row) => row.line)).toEqual(sites.map((site) => site.line));
  });
});

describe("allocationHeat", () => {
  const sites = auditResponse("categories").heap_sites;

  it("allocationHeat levels sites by allocated bytes", () => {
    const cells = allocationHeat(sites, "target.c");
    expect(cells.map((c) => [c.line, c.level])).toEqual([
      [13, 3],
      [24, 3],
      [33, 2],
      [36, 2],
      [38, 5],
    ]);
    expect(cells.find((c) => c.line === 13)?.tooltip).toBe("Line 13 · 3 allocs · 48 B allocated · 48 B in use at exit · via malloc");
    expect(cells.find((c) => c.line === 33)?.tooltip).toBe("Line 33 · 1 alloc · 16 B allocated · via malloc");
    expect(allocationHeat(sites, "other.c")).toEqual([]);
    expect(allocationHeat(sites, "main.c", () => "main.c")).toHaveLength(5);
    expect(allocationHeat([], "target.c")).toEqual([]);
  });

  it("allocationHeat describes a free-only site", () => {
    const cell = allocationHeat(sites, "target.c").find((c) => c.line === 36);
    expect(cell).toEqual({ line: 36, level: 2, tooltip: "Line 36 · 16 B freed · via free" });
  });
});

describe("auditIssueCount", () => {
  const errors = [diagnostic(), diagnostic({ id: "0xa", kind: "Leak_DefinitelyLost", bytes_leaked: 16, blocks_leaked: 1 })];

  it.each(["completed", "timeout", "error"] as const)("counts the diagnostics of a %s audit", (status) => {
    const result = { ...auditResponse("leak_and_uaf"), status, errors };
    expect(auditIssueCount(result)).toBe(errorCount(errors) + leakRecordCount(errors));
    expect(auditIssueCount(result)).toBeGreaterThan(0);
  });

  it("counts nothing without a run or when compilation failed", () => {
    expect(auditIssueCount(null)).toBe(0);
    expect(auditIssueCount({ ...auditResponse("compile_error"), errors })).toBe(0);
  });
});
