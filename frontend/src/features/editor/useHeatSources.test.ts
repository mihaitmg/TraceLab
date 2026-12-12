import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { auditStore } from "../../session/auditStore";
import { editorStore } from "../../session/editorStore";
import { profileStore } from "../../session/profileStore";
import { auditResponse } from "../../test/auditFixtures";
import { costs, lineCost, profileOf, profileResponse } from "../../test/profileFixtures";
import type { HeatCell } from "./coverage";
import { CPU_HEAT_HINT, useHeatSources } from "./useHeatSources";

const CODE = "int main(void) { return 0; }\n";
const EXECUTION: HeatCell[] = [{ line: 1, level: 3, tooltip: "1 stop" }];

function profile(result = profileOf({ totals: costs({ ir: 100 }), lines: [lineCost({ line: 2, self_cost: costs({ ir: 80 }) })] }), code = CODE) {
  profileStore.setState({ status: "done", result, source: { code, stdin: "", simulateCache: false }, failure: null, durationMs: 1 });
}

function render(code = CODE) {
  return renderHook(({ source }) => useHeatSources(source, "", "target.c", EXECUTION), { initialProps: { source: code } });
}

afterEach(() => {
  act(() => {
    profileStore.getState().clear();
    auditStore.getState().clear();
    editorStore.getState().setHeatAvailable("allocations", false);
    editorStore.getState().setHeatAvailable("cpu", false);
    editorStore.getState().setHeatMode("execution");
  });
});

describe("useHeatSources", () => {
  it("offers nothing but execution heat without reports", () => {
    const { result } = render();
    expect(result.current.heat).toBe(EXECUTION);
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
    expect(result.current.heat).toEqual([{ line: 2, level: 5, tooltip: "Line 2 · 80 Ir (80% of all) in main" }]);
    expect(result.current.toggle.cpuPartial).toBe(false);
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
    expect(result.current.heat).not.toBe(EXECUTION);
    expect(result.current.heat.length).toBeGreaterThan(0);
  });
});
