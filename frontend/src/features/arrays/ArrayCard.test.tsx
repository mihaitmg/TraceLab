import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { arraySnapshot, snapshot } from "../../test/builders";
import { ArrayCard } from "./ArrayCard";

describe("ArrayCard value origins", () => {
  it("never shows the leaf's origins on a caller's array of the same name", () => {
    const caller = arraySnapshot("arr", [4, 7, 9], { frame_depth: 0 });
    const frame = snapshot(3, {
      call_stack: ["main", "partition"],
      arrays: [caller],
      stack_frames: { locals: { pivot: 9 }, hazards: {}, callers: [] },
      value_origins: { pivot: { array: "arr", index: 2 } },
    });
    render(<ArrayCard array={caller} frame={frame} previous={null} nodes={[]} />);
    expect(screen.queryAllByText(/pivot/)).toHaveLength(0);
  });

  it("shows the leaf's origins on the leaf's own array", () => {
    const leaf = arraySnapshot("arr", [4, 7, 9], { frame_depth: 1 });
    const frame = snapshot(3, {
      call_stack: ["main", "partition"],
      arrays: [leaf],
      stack_frames: { locals: { pivot: 9 }, hazards: {}, callers: [] },
      value_origins: { pivot: { array: "arr", index: 2 } },
    });
    render(<ArrayCard array={leaf} frame={frame} previous={null} nodes={[]} />);
    expect(screen.getByText("pivot ← [2]")).toBeInTheDocument();
  });

  it("reserves room for every badge stacked on one slot", () => {
    const array = arraySnapshot("a", [5, 6], { active_indices: { i: 0 } });
    const frame = snapshot(1, {
      arrays: [array],
      stack_frames: { locals: { lo: 5, first: 5, i: 0 }, hazards: {}, callers: [] },
      value_origins: { lo: { array: "a", index: 0 }, first: { array: "a", index: 0 } },
    });
    render(<ArrayCard array={array} frame={frame} previous={null} nodes={[]} />);
    // One cursor and two origins share slot 0: three 24 px badges.
    expect(screen.getByText("lo ← [0]").parentElement?.style.minHeight).toBe("72px");
  });
});
