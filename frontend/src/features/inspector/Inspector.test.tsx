import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type { ExecutionSnapshot } from "../../api/contracts";
import { traceStore } from "../../session/traceStore";
import { arrayFrame } from "../../test/arrayFixtures";
import { snapshot, withoutCallerFields } from "../../test/builders";
import { Inspector } from "./Inspector";

function load(...frames: ExecutionSnapshot[]) {
  traceStore.setState({ frames, cursor: frames.length - 1, status: "completed", selectedFrame: null });
}

function frameButtons(): HTMLElement[] {
  return within(screen.getByRole("list", { name: "Call stack frames" })).getAllByRole("button");
}

/** Local names in table order, and the subset marked new since the previous stop. */
function locals(): { names: string[]; fresh: string[] } {
  const cells = screen.queryAllByRole("row").map((row) => within(row).getAllByRole("cell")[0]!);
  return {
    names: cells.map((cell) => cell.getAttribute("title") ?? ""),
    fresh: cells.filter((cell) => within(cell).queryByText("new") !== null).map((cell) => cell.getAttribute("title") ?? ""),
  };
}

function localsHeading(): HTMLElement {
  return screen.getByRole("heading", { name: /^Locals/ });
}

afterEach(() => {
  act(() => {
    traceStore.getState().reset();
  });
});

describe("Inspector call stack", () => {
  it("lists every frame innermost first, with the leaf current and its locals shown", () => {
    load(arrayFrame("quicksort_swap_before"));
    render(<Inspector />);
    const buttons = frameButtons();
    expect(buttons.map((b) => b.getAttribute("title"))).toEqual([
      "Current frame swap() at line 6",
      "Inspect partition(), suspended at line 16",
      "Inspect quick_sort(), suspended at line 25",
      "Inspect main(), suspended at line 33",
    ]);
    expect(buttons.map((b) => b.getAttribute("aria-current"))).toEqual(["true", null, null, null]);
    expect(localsHeading()).toHaveTextContent("swap()");
    expect(localsHeading()).not.toHaveTextContent("caller");
    expect(locals().names).toEqual(["a", "b", "t"]);
  });

  it("shows a clicked caller's locals as suspended at its call site, then follows the leaf again", () => {
    load(arrayFrame("quicksort_swap_before"));
    render(<Inspector />);
    fireEvent.click(screen.getByTitle("Inspect partition(), suspended at line 16"));

    expect(traceStore.getState().selectedFrame).toEqual({ depth: 2, func: "partition" });
    expect(frameButtons().map((b) => b.getAttribute("aria-current"))).toEqual([null, "true", null, null]);
    expect(localsHeading()).toHaveTextContent("partition()caller");
    expect(screen.getByText("Suspended at line 16, waiting for its callee to return.")).toBeInTheDocument();
    expect(locals().names).toEqual(["j", "arr", "low", "high", "pivot", "i"]);

    fireEvent.click(screen.getByTitle("Current frame swap() at line 6"));
    expect(traceStore.getState().selectedFrame).toBeNull();
    expect(locals().names).toEqual(["a", "b", "t"]);
  });

  it("diffs a caller against its own scope at the previous stop, not against the leaf", () => {
    // partition() was the leaf at the previous stop; i and j were declared since.
    load(arrayFrame("quicksort_pivot"), arrayFrame("quicksort_swap_before"));
    render(<Inspector />);
    // swap() was entered at this stop: a new frame has nothing to diff against.
    expect(locals()).toEqual({ names: ["a", "b", "t"], fresh: [] });
    fireEvent.click(screen.getByTitle("Inspect partition(), suspended at line 16"));
    expect(locals().fresh).toEqual(["j", "i"]);
  });

  it("marks value origins in the leaf frame only", () => {
    const frame = snapshot(4, {
      call_stack: ["main", "visit"],
      stack_frames: { locals: { best: 7 }, hazards: {}, callers: [{ depth: 0, function: "main", line: 12, locals: { best: 3 }, hazards: {} }] },
      value_origins: { best: { array: "costs", index: 2 } },
    });
    load(frame);
    render(<Inspector />);
    expect(screen.getByTitle("best was loaded from costs[2]")).toHaveTextContent("← costs[2]");
    fireEvent.click(screen.getByTitle("Inspect main(), suspended at line 12"));
    expect(locals().names).toEqual(["best"]);
    expect(screen.queryByTitle("best was loaded from costs[2]")).toBeNull();
  });

  it("lists callers of a snapshot without caller scopes and still shows the leaf's locals", () => {
    load(withoutCallerFields(arrayFrame("quicksort_swap_before")));
    render(<Inspector />);
    expect(frameButtons().map((b) => b.getAttribute("title"))).toEqual([
      "Current frame swap() at line 6",
      "Inspect partition(), suspended",
      "Inspect quick_sort(), suspended",
      "Inspect main(), suspended",
    ]);
    expect(locals().names).toEqual(["a", "b", "t"]);
    fireEvent.click(screen.getByTitle("Inspect partition(), suspended"));
    expect(screen.getByText("No variables in scope at this line.")).toBeInTheDocument();
  });

  it("asks for a run before anything is recorded", () => {
    render(<Inspector />);
    expect(screen.getByText("Not running.")).toBeInTheDocument();
    expect(screen.getByText("Run a program to inspect its frame.")).toBeInTheDocument();
  });
});
