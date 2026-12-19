import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ExecutionSnapshot } from "../../api/contracts";
import { traceStore } from "../../session/traceStore";
import { arrayFrame } from "../../test/arrayFixtures";
import { snapshot, withoutCallerFields } from "../../test/builders";
import { safetyFrame } from "../../test/safetyFixtures";
import { InfoTip } from "../../components/InfoTip";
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

function localRow(name: string): HTMLElement {
  const row = screen.getAllByTitle(name).find((el) => el.tagName === "TD")?.closest("tr");
  if (!row) throw new Error(`no row for local ${name}`);
  return row;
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

  it("flags gone as a dangling [FREED] pointer right after free(gone)", () => {
    load(safetyFrame("uaf_before_free"), safetyFrame("uaf_after_free"));
    render(<Inspector />);
    const gone = localRow("gone");
    expect(gone).toHaveAttribute("data-hazard", "dangling");
    expect(gone).toHaveTextContent("→ 0x405030[FREED]");
    expect(within(gone).getByText("→ 0x405030")).toHaveClass("text-rose-300");
    expect(within(gone).getByTitle("gone is dangling: it still points to freed block 0x405030")).toHaveTextContent("[FREED]");
    expect(localRow("kept")).not.toHaveAttribute("data-hazard");
  });

  it("tags stale with a UAF read warning instead of the usual green value", () => {
    load(safetyFrame("uaf_after_free"), safetyFrame("uaf_read"));
    render(<Inspector />);
    const stale = localRow("stale");
    expect(stale).toHaveAttribute("data-hazard", "uaf_read");
    const value = within(stale).getByText(String(safetyFrame("uaf_read").stack_frames.locals.stale));
    expect(value).toHaveClass("text-rose-300");
    expect(value).not.toHaveClass("text-emerald-300");
    expect(within(stale).getByTitle("stale holds a value read from freed memory by gone->id at line 19")).toHaveTextContent("⚠ UAF read");
    expect(localRow("gone")).toHaveAttribute("data-hazard", "dangling");
  });

  it("tags values read out of bounds in amber", () => {
    load(safetyFrame("oob_read"));
    render(<Inspector />);
    const total = localRow("total");
    expect(total).toHaveAttribute("data-hazard", "oob_read");
    expect(within(total).getByText("⚠ OOB read")).toHaveClass("text-amber-200");
    expect(within(total).getByText("23")).toHaveClass("text-amber-300");
  });

  it("shows a caller's own hazards when it is inspected", () => {
    const frame = snapshot(6, {
      call_stack: ["main", "walk"],
      stack_frames: {
        locals: { cell: "0x405060" },
        hazards: {},
        callers: [{ depth: 0, function: "main", line: 11, locals: { gone: "0x405030" }, hazards: { gone: { kind: "dangling", address: "0x405030", freed_via: "tcache", line: null, expression: null } } }],
      },
    });
    load(frame);
    render(<Inspector />);
    expect(localRow("cell")).not.toHaveAttribute("data-hazard");
    fireEvent.click(screen.getByTitle("Inspect main(), suspended at line 11"));
    expect(within(localRow("gone")).getByText("[FREED]")).toHaveAttribute(
      "title",
      "gone is dangling: it still points to freed block 0x405030 (released, found in the allocator's tcache)",
    );
  });

  it("asks for a run before anything is recorded", () => {
    render(<Inspector />);
    expect(screen.getByText("Not running.")).toBeInTheDocument();
    expect(screen.getByText("Run a program to inspect its frame.")).toBeInTheDocument();
  });

  describe("bit inspector", () => {
    const numeric = () => snapshot(0, { stack_frames: { locals: { big: -2, inf: "∞" }, hazards: {}, callers: [] } });

    it("opens the bits of a numeric local inline, with the type caveat", () => {
      act(() => {
        load(numeric());
      });
      render(<Inspector />);
      expect(screen.queryByRole("button", { name: "Inspect bits of inf" })).not.toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "Inspect bits of big" }));
      const panel = screen.getByRole("region", { name: "Bits of big" });
      expect(panel).toHaveTextContent("0xFFFFFFFE");
      expect(panel).toHaveTextContent("C types are not part of the recording");
      expect(within(panel).getByRole("button", { name: "int32" })).toHaveAttribute("aria-pressed", "true");
    });

    it("switches the width and closes on Escape", () => {
      act(() => {
        load(numeric());
      });
      render(<Inspector />);
      fireEvent.click(screen.getByRole("button", { name: "Inspect bits of big" }));
      const panel = screen.getByRole("region", { name: "Bits of big" });
      fireEvent.click(within(panel).getByRole("button", { name: "int64" }));
      expect(panel).toHaveTextContent("0xFFFFFFFFFFFFFFFE");
      fireEvent.keyDown(document, { key: "Escape" });
      expect(screen.queryByRole("region", { name: "Bits of big" })).not.toBeInTheDocument();
    });

    it("stays open on presses elsewhere, so stepping by mouse keeps it, and closes from its button", () => {
      act(() => {
        load(numeric());
      });
      render(<Inspector />);
      fireEvent.click(screen.getByRole("button", { name: "Inspect bits of big" }));
      fireEvent.mouseDown(document.body);
      const panel = screen.getByRole("region", { name: "Bits of big" });
      fireEvent.click(within(panel).getByRole("button", { name: "Close bits of big" }));
      expect(screen.queryByRole("region", { name: "Bits of big" })).not.toBeInTheDocument();
    });

    it("keeps a local named bits apart from its own bit inspector row", () => {
      const errors = vi.spyOn(console, "error").mockImplementation(() => undefined);
      act(() => {
        load(snapshot(0, { stack_frames: { locals: { bits: 5 }, hazards: {}, callers: [] } }));
      });
      render(<Inspector />);
      fireEvent.click(screen.getByRole("button", { name: "Inspect bits of bits" }));
      expect(localRow("bits")).toBeInTheDocument();
      expect(screen.getByRole("region", { name: "Bits of bits" })).toHaveTextContent("0x00000005");
      expect(errors).not.toHaveBeenCalled();
      errors.mockRestore();
    });

    it("toggles closed when the same value is clicked again, and stays open across steps", () => {
      const next = snapshot(1, { stack_frames: { locals: { big: -3, inf: "∞" }, hazards: {}, callers: [] } });
      act(() => {
        traceStore.setState({ frames: [numeric(), next], cursor: 0, status: "completed", selectedFrame: null });
      });
      render(<Inspector />);
      fireEvent.click(screen.getByRole("button", { name: "Inspect bits of big" }));
      act(() => {
        traceStore.getState().seek(1);
      });
      expect(screen.getByRole("region", { name: "Bits of big" })).toHaveTextContent("0xFFFFFFFD");
      const toggle = screen.getByRole("button", { name: "Inspect bits of big" });
      fireEvent.mouseDown(toggle);
      fireEvent.click(toggle);
      expect(screen.queryByRole("region", { name: "Bits of big" })).not.toBeInTheDocument();
    });

    it("leaves the bits open when Escape closes a note opened over them", () => {
      act(() => {
        load(numeric());
      });
      render(
        <>
          <Inspector />
          <InfoTip label="About locals">Help</InfoTip>
        </>,
      );
      fireEvent.click(screen.getByRole("button", { name: "Inspect bits of big" }));
      fireEvent.click(screen.getByRole("button", { name: "About locals" }));
      expect(screen.getByRole("tooltip", { hidden: true })).toBeVisible();

      fireEvent.keyDown(document, { key: "Escape" });
      expect(screen.getByRole("tooltip", { hidden: true })).not.toBeVisible();
      expect(screen.getByRole("region", { name: "Bits of big" })).toBeInTheDocument();

      fireEvent.keyDown(document, { key: "Escape" });
      expect(screen.queryByRole("region", { name: "Bits of big" })).not.toBeInTheDocument();
    });

    it("names the stored row when float32 rounds the recorded number", () => {
      act(() => {
        load(snapshot(0, { stack_frames: { locals: { x: 0.1 }, hazards: {}, callers: [] } }));
      });
      render(<Inspector />);
      fireEvent.click(screen.getByRole("button", { name: "Inspect bits of x" }));
      fireEvent.click(screen.getByRole("button", { name: "float32" }));
      expect(screen.getByRole("region", { name: "Bits of x" })).toHaveTextContent(
        "float32 cannot hold the recorded number exactly: it stores the nearest representable value, shown in the stored row above.",
      );
    });
  });

  describe("value changes", () => {
    const at = (step: number, big: number) => snapshot(step, { stack_frames: { locals: { big }, hazards: {}, callers: [] } });

    it("keeps keyboard focus on a value's inspect button when the value changes", () => {
      act(() => {
        traceStore.setState({ frames: [at(0, 1), at(1, 2), at(2, 3)], cursor: 0, status: "completed", selectedFrame: null });
      });
      render(<Inspector />);
      const button = screen.getByRole("button", { name: "Inspect bits of big" });
      button.focus();
      act(() => {
        traceStore.getState().seek(1);
      });
      expect(screen.getByRole("button", { name: "Inspect bits of big" })).toBe(button);
      expect(document.activeElement).toBe(button);
    });

    it("replays the change pulse on consecutive changes without remounting the row", () => {
      act(() => {
        traceStore.setState({ frames: [at(0, 1), at(1, 2), at(2, 3), at(3, 3)], cursor: 0, status: "completed", selectedFrame: null });
      });
      render(<Inspector />);
      const row = localRow("big");
      const pulse = () => [...row.classList].filter((c) => c.startsWith("animate-change-pulse"));
      expect(pulse()).toEqual([]);
      act(() => {
        traceStore.getState().seek(1);
      });
      const first = pulse();
      expect(first).toHaveLength(1);
      act(() => {
        traceStore.getState().seek(2);
      });
      const second = pulse();
      expect(second).toHaveLength(1);
      // A different animation name restarts the animation on the same element.
      expect(second).not.toEqual(first);
      expect(localRow("big")).toBe(row);
      act(() => {
        traceStore.getState().seek(3);
      });
      expect(pulse()).toEqual([]);
    });
  });
});
