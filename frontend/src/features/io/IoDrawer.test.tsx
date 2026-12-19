import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { traceStore } from "../../session/traceStore";
import { workspaceStore } from "../../session/workspaceStore";
import { completed } from "../../test/builders";
import { IoDrawer } from "./IoDrawer";

afterEach(() => {
  act(() => {
    traceStore.getState().reset();
    workspaceStore.getState().setStdin("");
  });
});

describe("IoDrawer", () => {
  it("shows the exit status and output of a run that recorded no frame", () => {
    act(() => {
      traceStore.setState({ status: "completed", frames: [], cursor: 0, completion: completed(0, { exit_code: 3, stdout_delta: "hello\n" }) });
    });
    render(<IoDrawer />);
    expect(screen.getByText("exit code 3")).toBeInTheDocument();
    expect(screen.getByText("hello")).toBeInTheDocument();
  });

  it("exposes its two views as tabs tied to one panel", () => {
    render(<IoDrawer />);
    expect(screen.getByRole("tablist", { name: "Program I/O" })).toBeInTheDocument();
    const output = screen.getByRole("tab", { name: "Output" });
    const input = screen.getByRole("tab", { name: /Input \(stdin\)/ });
    expect(output).toHaveAttribute("aria-selected", "true");
    expect(input).toHaveAttribute("aria-selected", "false");
    expect(input).toHaveAttribute("tabindex", "-1");
    const panel = screen.getByRole("tabpanel");
    expect(output).toHaveAttribute("aria-controls", panel.id);
    expect(panel).toHaveAttribute("aria-labelledby", output.id);
    output.focus();
    fireEvent.keyDown(output, { key: "ArrowRight" });
    expect(input).toHaveFocus();
    expect(input).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("textbox", { name: "Program input (stdin)" })).toBeInTheDocument();
  });

  it("says whether it is expanded, and what it collapses", () => {
    render(<IoDrawer />);
    const toggle = screen.getByRole("button", { name: "Collapse I/O panel" });
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(toggle).toHaveAttribute("aria-controls", screen.getByRole("tabpanel").id);
    fireEvent.click(toggle);
    expect(screen.getByRole("button", { name: "Expand I/O panel" })).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("tabpanel")).toBeNull();
  });

  it("drops the tabs' panel reference while the panel is collapsed", () => {
    render(<IoDrawer />);
    fireEvent.click(screen.getByRole("button", { name: "Collapse I/O panel" }));
    for (const tab of screen.getAllByRole("tab")) expect(tab).not.toHaveAttribute("aria-controls");
    fireEvent.click(screen.getByRole("button", { name: "Expand I/O panel" }));
    const panel = screen.getByRole("tabpanel");
    for (const tab of screen.getAllByRole("tab")) expect(tab).toHaveAttribute("aria-controls", panel.id);
  });

  it("counts stdin in UTF-8 bytes", () => {
    act(() => {
      workspaceStore.getState().setStdin("é€\n");
    });
    render(<IoDrawer />);
    // 2 + 3 + 1 bytes, though the string is 3 UTF-16 units long.
    expect(screen.getByRole("tab", { name: /Input \(stdin\)/ })).toHaveTextContent("6 B");
  });

  it("draws a focus ring on the stdin field in place of the outline it drops", () => {
    render(<IoDrawer />);
    fireEvent.click(screen.getByRole("tab", { name: /Input \(stdin\)/ }));
    const stdin = screen.getByRole("textbox", { name: "Program input (stdin)" });
    // The global :focus-visible outline would spill over the tab bar; an inset ring replaces it.
    expect(stdin).toHaveClass("outline-none", "focus-visible:ring-1", "focus-visible:ring-inset", "focus-visible:ring-sky-400");
  });

  it("shows its empty-output hint at WCAG AA contrast", () => {
    render(<IoDrawer />);
    // slate-600 on the panel was 2.5:1.
    expect(screen.getByText("Run the program to see its output here.")).toHaveClass("text-slate-400");
  });
});
