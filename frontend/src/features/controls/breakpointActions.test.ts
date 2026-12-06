import { act } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import { trail } from "../../test/builders";
import { editorStore } from "../../session/editorStore";
import { traceStore } from "../../session/traceStore";
import { workspaceStore } from "../../session/workspaceStore";
import { continueToNextBreakpoint, reverseContinueToBreakpoint, runToCursor, runToCursorState, toggleBreakpointAtCursor } from "./breakpointActions";

const REC = trail([
  ["main", 3],
  ["main", 4],
  ["main", 5],
]);

describe("runToCursorState", () => {
  it("enables run-to-cursor only for a line reached after the current step", () => {
    expect(runToCursorState(REC, 0, { file: "main.c", line: 5 }, "main.c")).toEqual({ enabled: true, title: "Run to line 5" });
    expect(runToCursorState(REC, 2, { file: "main.c", line: 4 }, "main.c")).toEqual({ enabled: false, title: "Line 4 is not reached after this step" });
  });

  it("explains a missing caret or recording", () => {
    expect(runToCursorState(REC, 0, null, "main.c")).toEqual({ enabled: false, title: "Place the cursor on a line in the editor" });
    expect(runToCursorState([], 0, { file: "main.c", line: 4 }, "main.c").enabled).toBe(false);
  });
});

describe("breakpoint actions", () => {
  beforeEach(() => {
    act(() => {
      traceStore.getState().reset();
      workspaceStore.getState().clearBreakpoints();
      editorStore.getState().setCursor(null);
      traceStore.setState({ frames: REC, status: "completed", cursor: 0 });
    });
  });

  it("continues and reverse-continues through the workspace's breakpoints", () => {
    workspaceStore.getState().setBreakpointLines(workspaceStore.getState().sourceName, [4, 5]);
    continueToNextBreakpoint();
    expect(traceStore.getState().cursor).toBe(1);
    continueToNextBreakpoint();
    expect(traceStore.getState().cursor).toBe(2);
    reverseContinueToBreakpoint();
    expect(traceStore.getState().cursor).toBe(1);
  });

  it("runs to the editor's caret line", () => {
    expect(runToCursor()).toBe(false);
    editorStore.getState().setCursor({ file: workspaceStore.getState().sourceName, line: 5 });
    expect(runToCursor()).toBe(true);
    expect(traceStore.getState().cursor).toBe(2);
  });

  it("toggles a breakpoint at the caret", () => {
    toggleBreakpointAtCursor();
    expect(workspaceStore.getState().breakpoints).toEqual([]);
    editorStore.getState().setCursor({ file: "main.c", line: 3 });
    toggleBreakpointAtCursor();
    expect(workspaceStore.getState().breakpoints).toEqual([{ file: "main.c", line: 3 }]);
  });
});
