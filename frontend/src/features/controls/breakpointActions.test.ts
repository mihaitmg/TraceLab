import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { trail } from "../../test/builders";
import { editorStore } from "../../session/editorStore";
import { breakpointHits } from "../../session/navigation";
import { traceStore } from "../../session/traceStore";
import { workspaceStore } from "../../session/workspaceStore";
import { continueToNextBreakpoint, reverseContinueToBreakpoint, runToCursor, runToCursorState, toggleBreakpointAtCursor, useBreakpointHits } from "./breakpointActions";

vi.mock("../../session/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../session/navigation")>();
  return { ...actual, breakpointHits: vi.fn(actual.breakpointHits) };
});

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

  it("works out the breakpoint hits once for every view of the same recording", () => {
    act(() => {
      workspaceStore.getState().setBreakpointLines(workspaceStore.getState().sourceName, [4]);
    });
    vi.mocked(breakpointHits).mockClear();
    // The execution bar and the timeline each ask for the hits.
    const { result } = renderHook(() => [useBreakpointHits(), useBreakpointHits()] as const);
    expect(result.current[0]).toEqual([1]);
    expect(result.current[1]).toBe(result.current[0]);
    expect(breakpointHits).toHaveBeenCalledTimes(1);

    act(() => {
      traceStore.setState((s) => ({ frames: s.frames.concat(trail([["main", 4]])) }));
    });
    expect(result.current[0]).toEqual([1, 3]);
    expect(breakpointHits).toHaveBeenCalledTimes(2);
  });

  it("toggles a breakpoint at the caret", () => {
    toggleBreakpointAtCursor();
    expect(workspaceStore.getState().breakpoints).toEqual([]);
    editorStore.getState().setCursor({ file: "main.c", line: 3 });
    toggleBreakpointAtCursor();
    expect(workspaceStore.getState().breakpoints).toEqual([{ file: "main.c", line: 3 }]);
  });
});
