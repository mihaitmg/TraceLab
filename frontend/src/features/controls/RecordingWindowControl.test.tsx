import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type { LineEdit } from "../../session/breakpoints";
import { editorStore } from "../../session/editorStore";
import { workspaceStore } from "../../session/workspaceStore";
import { RecordingWindowControl } from "./RecordingWindowControl";

afterEach(() => {
  act(() => {
    workspaceStore.getState().setWindow(null);
    editorStore.getState().setCursor(null);
  });
});

const insertAbove = (line: number): LineEdit => ({
  range: { startLineNumber: line, startColumn: 1, endLineNumber: line, endColumn: 1 },
  text: ";\n",
});

/** Twenty one-line statements, the caret on `line`. */
function twentyLines(line: number) {
  act(() => {
    workspaceStore
      .getState()
      .setCode(Array.from({ length: 20 }, () => ";").join("\n"));
    editorStore
      .getState()
      .setCursor({ file: workspaceStore.getState().sourceName, line });
  });
}

function moveCaretOutside(line: number) {
  // A click in the editor: a press outside the popover, then the caret moves.
  fireEvent.mouseDown(document.body);
  act(() => {
    editorStore
      .getState()
      .setCursor({ file: workspaceStore.getState().sourceName, line });
  });
}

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

  it("stays closed when it is enabled again after being disabled while open", () => {
    twentyLines(1);
    const view = render(<RecordingWindowControl />);
    fireEvent.click(screen.getByRole("button", { name: "Window" }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    view.rerender(<RecordingWindowControl disabled />);
    expect(screen.queryByRole("dialog")).toBeNull();
    view.rerender(<RecordingWindowControl />);
    expect(screen.queryByRole("dialog")).toBeNull();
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

  it("keeps an unsaved draft across a click in the editor", () => {
    twentyLines(4);
    render(<RecordingWindowControl />);
    fireEvent.click(screen.getByRole("button", { name: "Window" }));
    fireEvent.click(
      screen.getByRole("button", { name: "Use caret line for start" }),
    );
    moveCaretOutside(11);
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Window" }));
    expect(screen.getByLabelText<HTMLInputElement>("Start line").value).toBe(
      "4",
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Use caret line for stop" }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    expect(workspaceStore.getState().window).toEqual({
      start: { line: 4, hit: 1 },
      stop: { line: 11, hit: 1 },
    });
  });

  it("reseeds the draft from the saved window after Apply or Clear", () => {
    twentyLines(6);
    render(<RecordingWindowControl />);
    fireEvent.click(screen.getByRole("button", { name: "Window" }));
    fireEvent.click(
      screen.getByRole("button", { name: "Use caret line for start" }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    fireEvent.click(screen.getByRole("button", { name: "Window: L6 → end" }));
    fireEvent.change(screen.getByLabelText("Stop line"), {
      target: { value: "9" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Clear" }));
    fireEvent.click(screen.getByRole("button", { name: "Window" }));
    expect(screen.getByLabelText<HTMLInputElement>("Start line").value).toBe(
      "",
    );
    expect(screen.getByLabelText<HTMLInputElement>("Stop line").value).toBe("");
  });

  it("drops the draft when another program or window replaces the workspace", () => {
    twentyLines(5);
    render(<RecordingWindowControl />);
    fireEvent.click(screen.getByRole("button", { name: "Window" }));
    fireEvent.click(
      screen.getByRole("button", { name: "Use caret line for start" }),
    );
    moveCaretOutside(8);
    act(() => {
      const ws = workspaceStore.getState();
      ws.replaceWorkspace({
        code: ws.code,
        stdin: "",
        presetId: null,
        sourceName: ws.sourceName,
      });
    });
    fireEvent.click(screen.getByRole("button", { name: "Window" }));
    expect(screen.getByLabelText<HTMLInputElement>("Start line").value).toBe(
      "",
    );
    moveCaretOutside(8);
    act(() => {
      workspaceStore
        .getState()
        .setWindow({ start: null, stop: { line: 12, hit: 2 } });
    });
    fireEvent.click(screen.getByRole("button", { name: "Window: start → L12" }));
    expect(screen.getByLabelText<HTMLInputElement>("Stop line").value).toBe(
      "12",
    );
    expect(screen.getByLabelText<HTMLInputElement>("Stop hit").value).toBe("2");
  });

  it("reseeds an untouched draft from a window the editor's edits moved", () => {
    twentyLines(1);
    act(() => {
      workspaceStore.getState().setWindow({ start: { line: 10, hit: 1 }, stop: null });
    });
    render(<RecordingWindowControl />);
    fireEvent.click(screen.getByRole("button", { name: "Window: L10 → end" }));
    fireEvent.click(screen.getByRole("button", { name: "Window: L10 → end" }));
    // Two lines inserted above line 10 move the window without a new revision.
    act(() => {
      workspaceStore.getState().remapWindow([insertAbove(1), insertAbove(1)], () => 80);
    });
    fireEvent.click(screen.getByRole("button", { name: "Window: L12 → end" }));
    expect(screen.getByLabelText<HTMLInputElement>("Start line").value).toBe("12");
    fireEvent.change(screen.getByLabelText("Stop line"), { target: { value: "15" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    expect(workspaceStore.getState().window).toEqual({ start: { line: 12, hit: 1 }, stop: { line: 15, hit: 1 } });
  });

  it("follows the moved window while the popover is open and untouched", () => {
    twentyLines(1);
    act(() => {
      workspaceStore.getState().setWindow({ start: { line: 10, hit: 2 }, stop: null });
    });
    render(<RecordingWindowControl />);
    fireEvent.click(screen.getByRole("button", { name: "Window: L10 → end" }));
    act(() => {
      workspaceStore.getState().remapWindow([insertAbove(1)], () => 80);
    });
    expect(screen.getByLabelText<HTMLInputElement>("Start line").value).toBe("11");
    expect(screen.getByLabelText<HTMLInputElement>("Start hit").value).toBe("2");
  });

  it("applies the window with Enter in a field", () => {
    twentyLines(1);
    render(<RecordingWindowControl />);
    fireEvent.click(screen.getByRole("button", { name: "Window" }));
    const start = screen.getByLabelText("Start line");
    fireEvent.change(start, { target: { value: "3" } });
    fireEvent.submit(start);
    expect(workspaceStore.getState().window).toEqual({ start: { line: 3, hit: 1 }, stop: null });
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("refuses a hit typed without its line", () => {
    twentyLines(1);
    render(<RecordingWindowControl />);
    fireEvent.click(screen.getByRole("button", { name: "Window" }));
    fireEvent.change(screen.getByLabelText("Stop hit"), { target: { value: "4" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    expect(screen.getByRole("alert").textContent).toBe("The stop hit needs a stop line.");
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
