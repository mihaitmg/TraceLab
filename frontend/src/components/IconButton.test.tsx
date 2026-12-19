import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { IconButton } from "./IconButton";

describe("IconButton", () => {
  it("names itself with its label and shortcut", () => {
    render(<IconButton icon={null} label="Run" shortcut="Ctrl+Enter" showLabel />);
    expect(screen.getByRole("button", { name: "Run (Ctrl+Enter)" })).toHaveAttribute("title", "Run (Ctrl+Enter)");
  });

  it("keeps white text on the primary fill at WCAG AA contrast, hovered too", () => {
    render(<IconButton icon={null} label="Run" shortcut="Ctrl+Enter" tone="primary" showLabel />);
    const button = screen.getByRole("button", { name: "Run (Ctrl+Enter)" });
    // White on sky-700 is 5.9:1 and on sky-800 7.9:1; on sky-600 it was 4.0:1, on sky-500 2.8:1.
    expect(button).toHaveClass("bg-sky-700", "hover:bg-sky-800", "text-white");
    expect(button.className).not.toMatch(/(^|\s)(hover:)?bg-sky-(500|600)(\s|$)/);
    // The shortcut hint was white at 70 % opacity: 2.7:1.
    expect(screen.getByText("Ctrl+Enter")).toHaveClass("opacity-90");
  });
});
