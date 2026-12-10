import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type { ExecutionSnapshot, MemoryWarning } from "../../api/contracts";
import { editorStore } from "../../session/editorStore";
import { traceStore } from "../../session/traceStore";
import { snapshot } from "../../test/builders";
import { safetyFrame } from "../../test/safetyFixtures";
import { MemoryWarningBanner } from "./MemoryWarningBanner";

function load(...frames: ExecutionSnapshot[]) {
  traceStore.setState({ frames, cursor: frames.length - 1, status: "completed", selectedFrame: null });
}

function banner(): HTMLElement | null {
  return screen.queryByRole("status", { name: "Memory safety warnings" });
}

function oob(index: number): MemoryWarning {
  return {
    kind: "out_of_bounds",
    access: "read",
    line: 10 + index,
    function: "main",
    expression: `a[${String(index)}]`,
    pointer: "a",
    address: null,
    freed_via: null,
    index,
    length: 2,
    target: null,
    allocation: null,
    leak_kind: null,
    last_reachable_step: null,
  };
}

afterEach(() => {
  act(() => {
    traceStore.getState().reset();
    editorStore.setState({ reveal: null });
  });
});

describe("MemoryWarningBanner", () => {
  it("banner shows a leak and jumps to its line", () => {
    const lost: MemoryWarning = {
      ...oob(0),
      kind: "leak",
      access: null,
      line: 30,
      expression: "chain",
      pointer: "chain",
      address: "0x4052a0",
      index: null,
      length: null,
      allocation: { line: 13, function: "make_link", size: 16, step: 4 },
      leak_kind: "definite",
      last_reachable_step: 11,
    };
    load(snapshot(12, { memory_warnings: [lost] }));
    render(<MemoryWarningBanner />);
    const shown = banner();
    expect(shown).toHaveTextContent("Memory leak");
    expect(shown).toHaveTextContent("16 B allocated at line 13 in make_link() · last held by chain");
    expect(shown?.className).toContain("border-orange-500/60");
    fireEvent.click(within(shown!).getByRole("button"));
    expect(editorStore.getState().reveal).toMatchObject({ line: 30, tone: "warning" });
  });

  it("stays hidden on steps without unsafe accesses, even while a pointer dangles", () => {
    load(safetyFrame("uaf_after_free"));
    render(<MemoryWarningBanner />);
    expect(banner()).toBeNull();
  });

  it("shows the use-after-free read of int stale = gone->id; on the step after it ran", () => {
    load(safetyFrame("uaf_after_free"), safetyFrame("uaf_read"));
    render(<MemoryWarningBanner />);
    const shown = banner();
    expect(shown).not.toBeNull();
    expect(shown).toHaveTextContent("Memory safety · step 9");
    const row = within(shown!).getByRole("button");
    expect(row).toHaveTextContent("Use-after-free readgone->idfreed block 0x405030 → staleline 19");
    expect(row).toHaveAttribute("title", "Use-after-free read at line 19 in main(): gone->id — freed block 0x405030 → stale. Click to show line 19.");
  });

  it("follows the replay cursor: stepping back to an earlier stop hides it", () => {
    load(safetyFrame("uaf_after_free"), safetyFrame("uaf_read"));
    render(<MemoryWarningBanner />);
    act(() => {
      traceStore.getState().stepBack();
    });
    expect(banner()).toBeNull();
  });

  it("jumps to the offending line with the warning's tone", () => {
    load(safetyFrame("oob_write"));
    render(<MemoryWarningBanner />);
    fireEvent.click(within(banner()!).getByRole("button"));
    expect(editorStore.getState().reveal).toMatchObject({ line: 18, tone: "warning" });
  });

  it("collapses a crowded step into a count", () => {
    load(snapshot(3, { memory_warnings: [oob(2), oob(3), oob(4), oob(5), oob(6)] }));
    render(<MemoryWarningBanner />);
    expect(within(banner()!).getAllByRole("button")).toHaveLength(3);
    expect(banner()).toHaveTextContent("+2 more on this step");
  });
});
