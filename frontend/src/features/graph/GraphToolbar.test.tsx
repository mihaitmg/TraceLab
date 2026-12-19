import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import type { ViewMode } from "./graphModel";
import { GraphToolbar } from "./GraphToolbar";

function Harness({ canProject }: { canProject: boolean }) {
  const [view, setView] = useState<ViewMode>("physical");
  return (
    <GraphToolbar
      view={view}
      canProject={canProject}
      onView={setView}
      topology="empty"
      layoutMode="auto"
      onLayoutMode={vi.fn()}
      onRelayout={vi.fn()}
      onZoom={vi.fn()}
    />
  );
}

describe("GraphToolbar view toggle", () => {
  it("keeps one tab stop and switches the view with the arrow keys", () => {
    render(<Harness canProject />);
    const logical = screen.getByRole("radio", { name: /Logical Graph/ });
    const physical = screen.getByRole("radio", { name: /Physical Memory/ });
    expect(physical).toHaveAttribute("tabindex", "0");
    expect(logical).toHaveAttribute("tabindex", "-1");
    physical.focus();
    fireEvent.keyDown(physical, { key: "ArrowLeft" });
    expect(logical).toHaveFocus();
    expect(logical).toBeChecked();
  });

  it("stays on the physical view when the logical one is unavailable", () => {
    render(<Harness canProject={false} />);
    const physical = screen.getByRole("radio", { name: /Physical Memory/ });
    physical.focus();
    fireEvent.keyDown(physical, { key: "ArrowRight" });
    expect(physical).toHaveFocus();
    expect(physical).toBeChecked();
  });

  it("keeps the chosen view at WCAG AA contrast", () => {
    render(<Harness canProject />);
    expect(screen.getByRole("radio", { name: /Physical Memory/ })).toHaveClass("bg-sky-700", "text-white");
  });
});
