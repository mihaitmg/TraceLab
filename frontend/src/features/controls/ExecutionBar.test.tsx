import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { trail } from "../../test/builders";
import { editorStore } from "../../session/editorStore";
import { traceStore } from "../../session/traceStore";
import { workspaceStore } from "../../session/workspaceStore";
import { ExecutionBar } from "./ExecutionBar";

const REC = trail([
  ["main", 3],
  ["main", 4],
  ["main>f", 9],
  ["main", 4],
  ["main", 5],
]);

const button = (name: RegExp) => screen.getByRole("button", { name });

describe("ExecutionBar breakpoint controls", () => {
  beforeEach(() => {
    act(() => {
      traceStore.setState({ frames: REC, status: "completed", cursor: 0 });
    });
  });

  afterEach(() => {
    act(() => {
      traceStore.getState().reset();
      workspaceStore.getState().clearBreakpoints();
      editorStore.getState().setCursor(null);
    });
  });

  it("shows the heap readout of the current step", () => {
    render(<ExecutionBar onRun={vi.fn()} />);
    expect(screen.getByRole("status", { name: "Heap usage" })).toHaveTextContent("Heap 0 B in 0 blocks · peak 0 B");
  });

  it("shows a compact leak-check label inline and the full explanation in the tooltip", () => {
    act(() => {
      traceStore.setState({ frames: REC.map((f) => ({ ...f, heap: { ...f.heap!, leak_check: "inconclusive" as const } })) });
    });
    render(<ExecutionBar onRun={vi.fn()} />);
    const chip = screen.getByRole("status", { name: "Heap usage" });
    expect(chip).toHaveTextContent("Heap 0 B in 0 blocks · peak 0 B· inconclusive");
    expect(chip).not.toHaveTextContent("cannot be inspected");
    expect(chip.getAttribute("title")).toContain("Leak check inconclusive: some references cannot be inspected");
  });

  it("keeps the heap readout in a slot fixed per breakpoint and reserves the step counter's digits", () => {
    render(<ExecutionBar onRun={vi.fn()} />);
    const slot = screen.getByTestId("heap-readout-slot");
    // Narrower below lg, so the timeline keeps room; never sized by the readout's text.
    expect(slot).toHaveClass("w-48", "md:w-72", "lg:w-[400px]", "shrink-0");
    expect(slot.className).not.toMatch(/(^|\s)w-\[400px\]/);
    expect(slot).toContainElement(screen.getByRole("status", { name: "Heap usage" }));
    expect(screen.getByText("1", { selector: "strong" }).style.width).toBe("1ch");
  });

  it("disables continue and reverse continue without breakpoints", () => {
    render(<ExecutionBar onRun={vi.fn()} />);
    expect(button(/^Continue/)).toBeDisabled();
    expect(button(/^Reverse continue/)).toBeDisabled();
    expect(screen.queryByText(/breakpoints?\b/)).not.toBeInTheDocument();
  });

  it("explains the run-to-cursor state in its title", () => {
    render(<ExecutionBar onRun={vi.fn()} />);
    expect(button(/^Run to cursor/)).toHaveAttribute("title", "Place the cursor on a line in the editor");
    act(() => {
      editorStore.getState().setCursor({ file: workspaceStore.getState().sourceName, line: 5 });
    });
    expect(button(/^Run to cursor/)).toHaveAttribute("title", "Run to line 5");
    expect(button(/^Run to cursor/)).toBeEnabled();
  });

  it("shows why run to cursor is disabled on a wrapper that still gets pointer events", () => {
    render(<ExecutionBar onRun={vi.fn()} />);
    const runTo = button(/^Run to cursor/);
    expect(runTo).toBeDisabled();
    // A disabled button gets no pointer events, so its own title never shows on hover.
    const wrapper = runTo.parentElement!;
    expect(wrapper.tagName).toBe("SPAN");
    expect(wrapper).toHaveAttribute("title", "Place the cursor on a line in the editor");
    expect(wrapper.className).not.toMatch(/pointer-events-none/);
  });

  it("announces the auto-play interval, not the slider's reversed position", () => {
    const initial = traceStore.getState().speedMs;
    act(() => {
      traceStore.getState().setSpeed(40);
    });
    render(<ExecutionBar onRun={vi.fn()} />);
    const slider = screen.getByRole("slider", { name: /Auto-play interval/ });
    expect(slider).toHaveAttribute("aria-valuetext", "40 ms per step");
    act(() => {
      traceStore.getState().setSpeed(1500);
    });
    expect(slider).toHaveAttribute("aria-valuetext", "1500 ms per step");
    act(() => {
      traceStore.getState().setSpeed(initial);
    });
  });

  it("continues to the next breakpoint hit and counts hits in the chip", () => {
    act(() => {
      workspaceStore.getState().setBreakpointLines(workspaceStore.getState().sourceName, [4, 9]);
    });
    render(<ExecutionBar onRun={vi.fn()} />);
    expect(screen.getByText(/2 breakpoints · 2 hits/)).toBeInTheDocument();
    fireEvent.click(button(/^Continue/));
    expect(traceStore.getState().cursor).toBe(1);
    expect(document.querySelectorAll("svg .tl-bp-tick")).toHaveLength(2);
  });

  it("clears every breakpoint from the chip", () => {
    act(() => {
      workspaceStore.getState().setBreakpointLines(workspaceStore.getState().sourceName, [4, 5]);
    });
    render(<ExecutionBar onRun={vi.fn()} />);
    fireEvent.click(button(/Clear all breakpoints/));
    expect(workspaceStore.getState().breakpoints).toEqual([]);
    expect(button(/^Continue/)).toBeDisabled();
  });
});
