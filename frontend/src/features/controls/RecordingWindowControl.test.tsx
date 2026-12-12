import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { workspaceStore } from "../../session/workspaceStore";
import { RecordingWindowControl } from "./RecordingWindowControl";

afterEach(() => {
  act(() => {
    workspaceStore.getState().setWindow(null);
  });
});

describe("RecordingWindowControl", () => {
  it("sets a window from the popover and labels the button with it", () => {
    act(() => {
      workspaceStore
        .getState()
        .setCode(Array.from({ length: 20 }, () => ";").join("\n"));
    });
    render(<RecordingWindowControl />);
    fireEvent.click(screen.getByRole("button", { name: "Window" }));
    fireEvent.change(screen.getByLabelText("Start line"), {
      target: { value: "4" },
    });
    fireEvent.change(screen.getByLabelText("Start hit"), {
      target: { value: "3" },
    });
    fireEvent.change(screen.getByLabelText("Stop line"), {
      target: { value: "9" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    expect(workspaceStore.getState().window).toEqual({
      start: { line: 4, hit: 3 },
      stop: { line: 9, hit: 1 },
    });
    const button = screen.getByRole("button", { name: "Window: L4 → L9" });
    expect(button.title).toBe(
      "Recording window: Records from line 4 (3rd hit) to line 9 (1st hit)",
    );
  });

  it("refuses a line past the source and clears the window", () => {
    act(() => {
      workspaceStore.getState().setCode("int main(void) {\n  return 0;\n}");
      workspaceStore
        .getState()
        .setWindow({ start: { line: 2, hit: 1 }, stop: null });
    });
    render(<RecordingWindowControl />);
    fireEvent.click(screen.getByRole("button", { name: "Window: L2 → end" }));
    fireEvent.change(screen.getByLabelText("Stop line"), {
      target: { value: "7" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    expect(screen.getByRole("alert").textContent).toBe(
      "The stop line must be between 1 and 3.",
    );
    fireEvent.click(screen.getByRole("button", { name: "Clear" }));
    expect(workspaceStore.getState().window).toBeNull();
  });

  it("is disabled while a trace runs", () => {
    render(<RecordingWindowControl disabled />);
    expect(screen.getByRole("button", { name: "Window" })).toHaveProperty(
      "disabled",
      true,
    );
  });
});
