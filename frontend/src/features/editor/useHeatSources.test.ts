import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { auditStore } from "../../session/auditStore";
import { editorStore } from "../../session/editorStore";
import { profileStore } from "../../session/profileStore";
import { profileViewStore } from "../../session/profileViewStore";
import { auditResponse } from "../../test/auditFixtures";
import { costs, lineCost, profileOf, profileResponse } from "../../test/profileFixtures";
import type { HeatCell } from "./coverage";
import { CPU_HEAT_HINT, useHeatSources } from "./useHeatSources";

const CODE = "int main(void) { return 0; }\n";
const EXECUTION: HeatCell[] = [{ line: 1, level: 3, tooltip: "1 stop" }];

function profile(result = profileOf({ totals: costs({ ir: 100 }), lines: [lineCost({ line: 2, self_cost: costs({ ir: 80 }) })] }), code = CODE) {
  profileStore.setState({ status: "done", result, source: { code, stdin: "", simulateCache: false, bindNow: true }, failure: null, durationMs: 1 });
}

/** The hook as the editor pane uses it: the recording supplies execution heat. */
function render(code = CODE) {
  return renderHook(
    ({ source }) => {
      const sources = useHeatSources(source, "", "target.c");
      return { ...sources, heat: sources.source === "execution" ? EXECUTION : sources.cells };
    },
    { initialProps: { source: code } },
  );
}

afterEach(() => {
  act(() => {
    profileStore.getState().clear();
    auditStore.getState().clear();
    editorStore.getState().setHeatAvailable("allocations", false);
    editorStore.getState().setHeatAvailable("cpu", false);
    editorStore.getState().setHeatMode("execution");
    profileViewStore.setState({ metric: "ir" });
  });
});

describe("useHeatSources", () => {
  it("offers nothing but execution heat without reports", () => {
    const { result } = render();
    expect(result.current.source).toBe("execution");
    expect(result.current.cells).toEqual([]);
    expect(result.current.toggle.available).toEqual({ allocations: false, cpu: false });
    expect(result.current.toggle.unavailableReason.cpu).toBe(CPU_HEAT_HINT);
  });

  it("shows CPU heat from a profile of the code on screen", () => {
    profile();
    const { result } = render();
    expect(editorStore.getState().heatAvailable.cpu).toBe(true);
    act(() => {
      editorStore.getState().setHeatMode("cpu");
    });
    expect(result.current.source).toBe("cpu");
    expect(result.current.heat).toEqual([{ line: 2, level: 5, tooltip: "Line 2 · 80 Ir (80% of all) in main" }]);
    expect(result.current.toggle.cpuPartial).toBe(false);
  });

  it("draws CPU heat in the active metric, and Ir for a run without a simulated cache", () => {
    const lines = [lineCost({ line: 2, self_cost: costs({ ir: 80, d1mr: 1 }) }), lineCost({ line: 3, self_cost: costs({ ir: 20, d1mr: 9 }) })];
    profile(profileOf({ totals: costs({ ir: 100, d1mr: 10 }), lines, cache: profileResponse("cache").cache }));
    const { result } = render();
    act(() => {
      editorStore.getState().setHeatMode("cpu");
      profileViewStore.getState().setMetric("l1");
    });
    expect(result.current.toggle.cpuTitle).toBe("Simulated L1 misses Callgrind counted on each line");
    expect(result.current.heat).toEqual([
      { line: 2, level: 2, tooltip: "Line 2 · simulated 1 L1 misses (10% of all) in main" },
      { line: 3, level: 5, tooltip: "Line 3 · simulated 9 L1 misses (90% of all) in main" },
    ]);
    act(() => {
      profile(profileOf({ totals: costs({ ir: 100 }), lines }));
    });
    expect(profileViewStore.getState().metric).toBe("ir");
    expect(result.current.heat.map((cell) => cell.line)).toEqual([2, 3]);
    expect(result.current.heat[0]!.tooltip).toBe("Line 2 · 80 Ir (80% of all) in main");
    expect(result.current.toggle.cpuTitle).toBe("Instructions (Ir) Callgrind counted on each line");
  });

  it("cpu heat falls back when stale", () => {
    profile();
    const { result, rerender } = render();
    act(() => {
      editorStore.getState().setHeatMode("cpu");
    });
    rerender({ source: `${CODE}// edited\n` });
    expect(result.current.heat).toBe(EXECUTION);
    expect(result.current.toggle.available.cpu).toBe(false);
    expect(editorStore.getState().heatMode).toBe("execution");
  });

  it("falls back when the profile is cleared", () => {
    profile();
    const { result } = render();
    act(() => {
      editorStore.getState().setHeatMode("cpu");
    });
    act(() => {
      profileStore.getState().clear();
    });
    expect(result.current.heat).toBe(EXECUTION);
    expect(editorStore.getState().heatMode).toBe("execution");
  });

  it("offers a partial profile's heat, marked partial, but not a compile error", () => {
    profile(profileResponse("timeout"));
    const partial = render();
    expect(partial.result.current.toggle).toMatchObject({ available: { cpu: true }, cpuPartial: true });
    partial.unmount();
    profile(profileResponse("compile_error"));
    expect(render().result.current.toggle.available.cpu).toBe(false);
  });

  it("keeps allocation heat from an audit of the code on screen", () => {
    act(() => {
      auditStore.setState({ status: "done", result: auditResponse("leak_and_uaf"), source: { code: CODE, stdin: "" }, failure: null, durationMs: 1 });
    });
    const { result } = render();
    expect(result.current.toggle.available).toEqual({ allocations: true, cpu: false });
    act(() => {
      editorStore.getState().setHeatMode("allocations");
    });
    expect(result.current.source).toBe("allocations");
    expect(result.current.heat.length).toBeGreaterThan(0);
  });
});
