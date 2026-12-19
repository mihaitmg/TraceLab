import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { EditorCorner } from "./EditorCorner";

const heat = { available: { allocations: false, cpu: false }, unavailableReason: { allocations: "Run the Memory audit first", cpu: "Run the CPU profile first" }, cpuPartial: false };

describe("EditorCorner", () => {
  it("lays the heat toggle and the replay lock out in one row, so the lock never covers the toggle", () => {
    render(<EditorCorner heat={heat} replay={{ live: false, onEdit: vi.fn() }} />);

    const corner = screen.getByTestId("editor-corner");
    expect(within(corner).getByRole("radiogroup", { name: "Heat" })).toBeInTheDocument();
    expect(within(corner).getByRole("button", { name: /Edit source/ })).toBeInTheDocument();
    // Only the row is positioned; its children flow side by side inside it.
    expect(corner.querySelectorAll(".absolute")).toHaveLength(0);
    expect(corner.className).toContain("flex");
  });

  it("wraps inside a narrow editor pane instead of running past its left edge", () => {
    render(<EditorCorner heat={heat} replay={{ live: false, onEdit: vi.fn() }} />);
    const corner = screen.getByTestId("editor-corner");
    expect(corner).toHaveClass("left-3", "right-3", "flex-wrap", "justify-end");
  });

  it("shows only the heat toggle without a loaded trace", () => {
    render(<EditorCorner heat={heat} replay={null} />);

    expect(screen.getByRole("radiogroup", { name: "Heat" })).toBeInTheDocument();
    expect(screen.queryByText("Replay")).not.toBeInTheDocument();
  });
});
