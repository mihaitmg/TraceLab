// @vitest-environment node
/// <reference types="node" />
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { defaultPreset, defaultPresetId, findPreset, PRESETS } from ".";

describe("presets", () => {
  it("bundles every curated program with a main()", () => {
    expect(PRESETS.length).toBeGreaterThanOrEqual(6);
    for (const preset of PRESETS) expect(preset.code).toMatch(/int main\(void\)/);
  });

  it("has unique ids and resolves them", () => {
    const ids = PRESETS.map((p) => p.id);
    expect(new Set(ids).size).toBe(ids.length);
    expect(findPreset("dijkstra")?.title).toMatch(/Dijkstra/);
    expect(defaultPreset().id).toBe("quicksort");
  });

  it("covers the required algorithm families", () => {
    for (const id of ["showcase-demo", "avl-rotations", "dijkstra", "dsu-parent-array", "matrix-min-path", "quicksort", "leak-and-uaf"]) {
      expect(findPreset(id), id).toBeDefined();
    }
  });

  it("opens quicksort normally and the showcase in the static demo", () => {
    expect(defaultPresetId(false)).toBe("quicksort");
    expect(defaultPresetId(true)).toBe("showcase-demo");
  });

  it("lists the showcase first", () => {
    expect(PRESETS[0]?.id).toBe("showcase-demo");
    expect(PRESETS[0]?.category).toBe("Showcase");
  });

  it("keeps the backend showcase fixture identical", () => {
    const fixture = readFileSync(new URL("../../../backend/tests/fixtures/c/showcase_demo.c", import.meta.url), "utf8");
    expect(findPreset("showcase-demo")?.code).toBe(fixture);
  });
});
