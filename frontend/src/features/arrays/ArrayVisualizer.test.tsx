import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ExecutionSnapshot } from "../../api/contracts";
import { traceStore } from "../../session/traceStore";
import { arrayFrame } from "../../test/arrayFixtures";
import { snapshot, withoutCallerFields } from "../../test/builders";
import { ArrayVisualizer } from "./ArrayVisualizer";

function load(...frames: ExecutionSnapshot[]) {
  traceStore.setState({ frames, cursor: frames.length - 1, status: "completed", selectedFrame: null });
}

function selectFrame(depth: number | null) {
  act(() => {
    traceStore.getState().selectFrame(depth);
  });
}

afterEach(() => {
  act(() => {
    traceStore.getState().reset();
  });
});

describe("ArrayVisualizer frames", () => {
  it("keeps main()'s matrices in a caller scope while min() runs", () => {
    load(arrayFrame("matrix_min_inside"));
    render(<ArrayVisualizer />);
    expect(screen.getByText(/has no arrays or matrices of its own/)).toHaveTextContent("min() has no arrays or matrices of its own.");
    const scope = screen.getByRole("region", { name: "Caller scope (main())" });
    expect(scope).toHaveTextContent("suspended at line 30");
    expect(within(scope).getByRole("article", { name: "Matrix cost" })).toBeInTheDocument();
    // The caller's [row][col] focus comes from its own subscripts, still proven while it waits.
    expect(within(scope).getByRole("article", { name: "Matrix dp" })).toHaveTextContent("dp[1][1]");
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("lists each caller holding arrays, innermost first", () => {
    load(arrayFrame("quicksort_swap_before"));
    render(<ArrayVisualizer />);
    const scopes = screen.getAllByRole("region");
    expect(scopes.map((s) => s.getAttribute("aria-label"))).toEqual(["Caller scope (partition())", "Caller scope (main())"]);
    expect(within(scopes[0]!).getByRole("article", { name: "Array arr" })).toBeInTheDocument();
    expect(within(scopes[1]!).getByRole("article", { name: "Array data" })).toBeInTheDocument();
  });

  it("inspects a picked caller and offers the way back to the leaf", () => {
    load(arrayFrame("matrix_min_inside"));
    render(<ArrayVisualizer />);
    selectFrame(0);
    const banner = screen.getByRole("status");
    expect(banner).toHaveTextContent("Inspecting caller frame main() · suspended at line 30");
    expect(screen.queryByRole("region")).toBeNull();
    expect(screen.getByRole("article", { name: "Matrix dp" })).toBeInTheDocument();

    fireEvent.click(within(banner).getByRole("button", { name: "Back to min()" }));
    expect(traceStore.getState().selectedFrame).toBeNull();
    expect(screen.queryByRole("status")).toBeNull();
    expect(screen.getByRole("region", { name: "Caller scope (main())" })).toBeInTheDocument();
  });

  it("hides arrays of frames deeper than the inspected caller and says how many", () => {
    load(arrayFrame("quicksort_swap_before"));
    render(<ArrayVisualizer />);
    selectFrame(0);
    expect(screen.getByRole("status")).toHaveTextContent("1 array of deeper frames hidden");
    expect(screen.getByRole("article", { name: "Array data" })).toBeInTheDocument();
    expect(screen.queryByRole("article", { name: "Array arr" })).toBeNull();
  });

  it("recognises a caller's int ** matrix from the caller's own locals", () => {
    const recorded = arrayFrame("pointer_matrix");
    const insideHelper = snapshot(recorded.step + 1, {
      call_stack: ["main", "fill"],
      arrays: recorded.arrays,
      stack_frames: { locals: { k: 2 }, hazards: {}, callers: [{ depth: 0, function: "main", line: recorded.line, locals: recorded.stack_frames.locals, hazards: {} }] },
    });
    load(insideHelper);
    render(<ArrayVisualizer />);
    const scope = screen.getByRole("region", { name: "Caller scope (main())" });
    expect(within(scope).getByRole("article", { name: "Matrix grid" })).toHaveTextContent("int **");
  });

  it("renders snapshots without the caller-frame fields as the leaf frame's arrays", () => {
    // Entering quick_sort() against a backend that predates `callers` / `frame_depth`
    // used to throw while grouping arrays and blank the whole app.
    load(withoutCallerFields(arrayFrame("quicksort_swap_before")));
    render(<ArrayVisualizer />);
    expect(screen.getByRole("article", { name: "Array data" })).toBeInTheDocument();
    expect(screen.getByRole("article", { name: "Array arr" })).toBeInTheDocument();
    expect(screen.queryByRole("region")).toBeNull();
    expect(screen.queryByText(/has no arrays or matrices of its own/)).toBeNull();
  });

  it("draws a recursive parameter name once per frame without colliding keys", () => {
    const errors = vi.spyOn(console, "error").mockImplementation(() => undefined);
    // main → quick_sort → partition, both callees holding `arr` (depths 1 and 2).
    const recorded = arrayFrame("quicksort_pivot");
    const arr = recorded.arrays.find((a) => a.name === "arr")!;
    expect(arr.frame_depth).toBe(2);
    load({ ...recorded, arrays: [...recorded.arrays, { ...arr, frame_depth: 1 }] });
    render(<ArrayVisualizer />);
    expect(screen.getAllByRole("article", { name: "Array arr" })).toHaveLength(2);
    expect(within(screen.getByRole("region", { name: "Caller scope (quick_sort())" })).getByRole("article", { name: "Array arr" })).toBeInTheDocument();

    selectFrame(1);
    expect(screen.getAllByRole("article", { name: "Array arr" })).toHaveLength(1);
    expect(screen.getByRole("status")).toHaveTextContent("1 array of deeper frames hidden");
    expect(errors).not.toHaveBeenCalled();
    errors.mockRestore();
  });

  it("shows the empty state when no frame holds an array", () => {
    load(snapshot(0, { call_stack: ["main", "f"] }));
    render(<ArrayVisualizer />);
    expect(screen.getByText("No arrays or matrices in scope")).toBeInTheDocument();
    expect(screen.getByText("int *v = malloc(...)")).toBeInTheDocument();
  });
});
