import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { editorStore } from "../../session/editorStore";
import { HeatModeToggle, type HeatModeToggleProps } from "./HeatModeToggle";

const REASONS = { allocations: "Run the Memory audit on this code to see allocation heat", cpu: "Run the CPU profile on this code to see CPU heat" };

function props(allocations: boolean, cpu: boolean, cpuPartial = false): HeatModeToggleProps {
  return { available: { allocations, cpu }, unavailableReason: REASONS, cpuPartial };
}

afterEach(() => {
  act(() => {
    editorStore.getState().setHeatAvailable("allocations", false);
    editorStore.getState().setHeatAvailable("cpu", false);
  });
});

describe("HeatModeToggle", () => {
  it("offers three sources and disables the unavailable ones with their reasons", () => {
    render(<HeatModeToggle {...props(false, false)} />);
    expect(screen.getAllByRole("radio").map((radio) => radio.textContent)).toEqual(["Steps", "Allocations", "CPU"]);
    const allocations = screen.getByRole("radio", { name: "Allocations" });
    expect(allocations).toBeDisabled();
    expect(allocations).toHaveAttribute("title", REASONS.allocations);
    const cpu = screen.getByRole("radio", { name: "CPU" });
    expect(cpu).toBeDisabled();
    expect(cpu).toHaveAttribute("title", REASONS.cpu);
    expect(screen.getByRole("radio", { name: "Steps" })).toBeChecked();
  });

  it("switches the heat source", () => {
    act(() => {
      editorStore.getState().setHeatAvailable("allocations", true);
      editorStore.getState().setHeatAvailable("cpu", true);
    });
    render(<HeatModeToggle {...props(true, true)} />);
    fireEvent.click(screen.getByRole("radio", { name: "Allocations" }));
    expect(editorStore.getState().heatMode).toBe("allocations");
    expect(screen.getByRole("radio", { name: "Allocations" })).toBeChecked();
    fireEvent.click(screen.getByRole("radio", { name: "CPU" }));
    expect(editorStore.getState().heatMode).toBe("cpu");
    expect(screen.getByRole("radio", { name: "CPU" })).toBeChecked();
    fireEvent.click(screen.getByRole("radio", { name: "Steps" }));
    expect(editorStore.getState().heatMode).toBe("execution");
    expect(screen.getByRole("radiogroup", { name: "Heat" })).toBeInTheDocument();
  });

  it("marks CPU heat from a partial profile", () => {
    render(<HeatModeToggle {...props(false, true, true)} />);
    const cpu = screen.getByRole("radio", { name: "CPU (partial profile)" });
    expect(cpu).toBeEnabled();
    expect(cpu.getAttribute("title")).toMatch(/partial profile/);
  });

  it("titles the CPU heat by the profile's active metric", () => {
    render(<HeatModeToggle {...props(false, true)} cpuTitle="Simulated L1 misses Callgrind counted on each line" />);
    expect(screen.getByRole("radio", { name: "CPU" })).toHaveAttribute("title", "Simulated L1 misses Callgrind counted on each line");
  });

  it("shows Steps while the stored source is unavailable", () => {
    act(() => {
      editorStore.getState().setHeatAvailable("cpu", true);
      editorStore.getState().setHeatMode("cpu");
    });
    render(<HeatModeToggle {...props(false, false)} />);
    expect(screen.getByRole("radio", { name: "Steps" })).toBeChecked();
  });

  it("keeps one tab stop and moves between available sources with the arrow keys", () => {
    act(() => {
      editorStore.getState().setHeatAvailable("cpu", true);
      editorStore.getState().setHeatMode("execution");
    });
    render(<HeatModeToggle {...props(false, true)} />);
    const steps = screen.getByRole("radio", { name: "Steps" });
    const cpu = screen.getByRole("radio", { name: "CPU" });
    expect(steps).toHaveAttribute("tabindex", "0");
    expect(cpu).toHaveAttribute("tabindex", "-1");
    steps.focus();
    fireEvent.keyDown(steps, { key: "ArrowRight" });
    expect(cpu).toHaveFocus();
    expect(cpu).toBeChecked();
    expect(editorStore.getState().heatMode).toBe("cpu");
    expect(cpu).toHaveAttribute("tabindex", "0");
    expect(steps).toHaveAttribute("tabindex", "-1");
  });

  it("keeps its caption and the chosen source at WCAG AA contrast", () => {
    render(<HeatModeToggle {...props(false, false)} />);
    // slate-500 on the toggle's slate-900 was 3.8:1; white on sky-600 4.0:1.
    expect(screen.getByText("Heat")).toHaveClass("text-slate-400");
    expect(screen.getByRole("radio", { name: "Steps" })).toHaveClass("bg-sky-700", "text-white");
  });
});
