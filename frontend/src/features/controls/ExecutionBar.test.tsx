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
