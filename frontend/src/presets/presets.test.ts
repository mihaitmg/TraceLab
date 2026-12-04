import { describe, expect, it } from "vitest";
import { defaultPreset, findPreset, PRESETS } from ".";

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
    for (const id of ["avl-rotations", "dijkstra", "dsu-parent-array", "matrix-min-path", "quicksort", "leak-and-uaf"]) {
      expect(findPreset(id), id).toBeDefined();
    }
  });
});
