import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { VisualizerPanel } from "./VisualizerPanel";

describe("VisualizerPanel tabs", () => {
  it("ties the selected tab to its panel and keeps one tab stop", () => {
    render(<VisualizerPanel />);
    const tabs = screen.getAllByRole("tab");
    const selected = screen.getByRole("tab", { selected: true });
    expect(selected).toHaveAttribute("tabindex", "0");
    expect(tabs.filter((tab) => tab !== selected).every((tab) => tab.getAttribute("tabindex") === "-1")).toBe(true);
    const panel = screen.getByRole("tabpanel");
    expect(selected).toHaveAttribute("aria-controls", panel.id);
    expect(panel).toHaveAttribute("aria-labelledby", selected.id);
    expect(panel).toHaveAccessibleName(selected.textContent);
  });

  it("moves between tabs with the arrow keys, wrapping at the ends", () => {
    render(<VisualizerPanel />);
    // The graph tab mounts Cytoscape, which jsdom cannot draw: stay on the other tabs.
    const arrays = screen.getByRole("tab", { name: /Arrays & matrices/ });
    const profile = screen.getByRole("tab", { name: /CPU & cache/ });
    fireEvent.click(arrays);
    arrays.focus();
    fireEvent.keyDown(arrays, { key: "ArrowLeft" });
    expect(profile).toHaveFocus();
    expect(profile).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tabpanel")).toHaveAccessibleName("CPU & cache");
    fireEvent.keyDown(profile, { key: "ArrowLeft" });
    expect(screen.getByRole("tab", { name: /Memory audit/ })).toHaveAttribute("aria-selected", "true");
    fireEvent.keyDown(screen.getByRole("tab", { name: /Memory audit/ }), { key: "Home" });
    expect(arrays).toHaveFocus();
    expect(arrays).toHaveAttribute("aria-selected", "true");
  });
});
