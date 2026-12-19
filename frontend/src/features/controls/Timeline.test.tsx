import { act, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type { MemoryWarning } from "../../api/contracts";
import { traceStore } from "../../session/traceStore";
import { completed, snapshot } from "../../test/builders";
import { LEAD_IN_TITLE, TAIL_TITLE, Timeline } from "./Timeline";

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

  it("may shrink below its content in the execution bar's row", () => {
    const { container } = render(<Timeline />);
    expect(container.firstElementChild).toHaveClass("min-w-0", "flex-1");
  });

  it("draws no heap strip for a recording without heap stats", () => {
    act(() => {
      traceStore.setState({ frames: [snapshot(1, { heap: null }), snapshot(2, { heap: null })], cursor: 0, status: "completed" });
    });
    render(<Timeline />);
    expect(screen.queryByRole("img", { name: /Heap usage/ })).toBeNull();
  });
});

describe("Timeline window caps", () => {
  it("draws a lead-in and a tail cap for a windowed recording", () => {
    act(() => {
      traceStore.setState({
        frames: [snapshot(1, { window: { start_line: 4, hit: 5 } }), snapshot(2)],
        completion: completed(2, { window: { start_reached: true, stop_reached: true, stop_line: 9, tail_fast_forwarded: true } }),
      });
    });
    render(<Timeline />);
    expect(screen.getByRole("img", { name: LEAD_IN_TITLE })).toBeTruthy();
    expect(screen.getByRole("img", { name: TAIL_TITLE })).toBeTruthy();
  });

  it("draws no cap for a whole-run recording", () => {
    act(() => {
      traceStore.setState({ frames: [snapshot(1), snapshot(2)], completion: null });
    });
    render(<Timeline />);
    expect(screen.queryByRole("img", { name: LEAD_IN_TITLE })).toBeNull();
    expect(screen.queryByRole("img", { name: TAIL_TITLE })).toBeNull();
  });
});
