import { act, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type { MemoryWarning } from "../../api/contracts";
import { traceStore } from "../../session/traceStore";
import { snapshot } from "../../test/builders";
import { Timeline } from "./Timeline";

function withHeap(step: number, live: number, leaked = 0, warnings: MemoryWarning[] = []) {
  const base = snapshot(step);
  return snapshot(step, { heap: { ...base.heap!, live_bytes: live, leaked_bytes: leaked, peak_bytes: live }, memory_warnings: warnings });
}

afterEach(() => {
  act(() => {
    traceStore.getState().reset();
  });
});

describe("Timeline", () => {
  it("Timeline draws the heap strip", () => {
    const leak = { kind: "leak", line: 9 } as MemoryWarning;
    act(() => {
      traceStore.setState({ frames: [withHeap(1, 0), withHeap(2, 48), withHeap(3, 48, 16, [leak])], cursor: 0, status: "completed" });
    });
    const { container } = render(<Timeline />);
    const strip = screen.getByRole("img", { name: "Heap usage, peak 48 B" });
    expect(strip.querySelectorAll("polygon")).toHaveLength(2);
    expect(strip.querySelectorAll(".tl-leak-tick")).toHaveLength(1);
    expect(container.querySelector("input[type=range]")).toBeInTheDocument();
  });

  it("draws no heap strip for a recording without heap stats", () => {
    act(() => {
      traceStore.setState({ frames: [snapshot(1, { heap: null }), snapshot(2, { heap: null })], cursor: 0, status: "completed" });
    });
    render(<Timeline />);
    expect(screen.queryByRole("img", { name: /Heap usage/ })).toBeNull();
  });
});
