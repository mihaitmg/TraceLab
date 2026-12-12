import { beforeEach, describe, expect, it } from "vitest";
import { defaultPreset, findPreset } from "../presets";
import { DEFAULT_SOURCE_NAME } from "./sourceFiles";
import { workspaceStore } from "./workspaceStore";

const KEY = "tracelab.workspace.v1";

describe("workspace store", () => {
  beforeEach(() => {
    window.localStorage.clear();
    workspaceStore.getState().clearBreakpoints();
  });

  it("toggles a breakpoint on and off", () => {
    workspaceStore.getState().toggleBreakpoint({ file: "main.c", line: 3 });
    expect(workspaceStore.getState().breakpoints).toEqual([{ file: "main.c", line: 3 }]);
    workspaceStore.getState().toggleBreakpoint({ file: "main.c", line: 3 });
    expect(workspaceStore.getState().breakpoints).toEqual([]);
  });

  it("replaces the lines of one file", () => {
    workspaceStore.getState().setBreakpointLines("main.c", [9, 4, 4]);
    expect(workspaceStore.getState().breakpoints).toEqual([
      { file: "main.c", line: 4 },
      { file: "main.c", line: 9 },
    ]);
  });

  it("clears breakpoints when a preset is loaded", () => {
    workspaceStore.getState().toggleBreakpoint({ file: "main.c", line: 3 });
    workspaceStore.getState().loadPreset("quicksort");
    expect(workspaceStore.getState().breakpoints).toEqual([]);
    expect(workspaceStore.getState().code).toBe(findPreset("quicksort")?.code);
  });

  it("replaces the whole workspace and clears breakpoints", () => {
    workspaceStore.getState().toggleBreakpoint({ file: "main.c", line: 3 });
    workspaceStore.getState().replaceWorkspace({ code: "int main(void){return 0;}", stdin: "1", presetId: null, sourceName: "prog.c" });
    expect(workspaceStore.getState()).toMatchObject({ code: "int main(void){return 0;}", stdin: "1", presetId: null, sourceName: "prog.c", breakpoints: [] });
  });

  it("bumps the window revision on a replaced window, not on a remap", () => {
    const ws = () => workspaceStore.getState();
    const before = ws().windowRevision;
    ws().setWindow({ start: { line: 2, hit: 1 }, stop: null });
    ws().remapWindow([], () => 1);
    expect(ws().windowRevision).toBe(before + 1);
    ws().loadPreset(defaultPreset().id);
    expect(ws().windowRevision).toBe(before + 2);
    ws().replaceWorkspace({ code: ws().code, stdin: "", presetId: null, sourceName: ws().sourceName });
    expect(ws().windowRevision).toBe(before + 3);
    const saved = JSON.parse(window.localStorage.getItem(KEY) ?? "{}") as { state?: Record<string, unknown> };
    expect(saved.state).not.toHaveProperty("windowRevision");
  });

  it("persists breakpoints and the buffer name", () => {
    workspaceStore.getState().toggleBreakpoint({ file: "main.c", line: 5 });
    const saved = JSON.parse(window.localStorage.getItem(KEY) ?? "{}") as { state?: Record<string, unknown> };
    expect(saved.state?.breakpoints).toEqual([{ file: "main.c", line: 5 }]);
    expect(saved.state?.sourceName).toBe(workspaceStore.getState().sourceName);
  });

  it("validates persisted breakpoints and defaults the buffer name on rehydrate", async () => {
    window.localStorage.setItem(
      KEY,
      JSON.stringify({ state: { code: "int main(){}", stdin: "", presetId: null, breakpoints: [{ file: "main.c", line: 2 }, "x"] }, version: 0 }),
    );
    await workspaceStore.persist.rehydrate();
    expect(workspaceStore.getState().breakpoints).toEqual([{ file: "main.c", line: 2 }]);
    expect(workspaceStore.getState().sourceName).toBe(DEFAULT_SOURCE_NAME);
    expect(DEFAULT_SOURCE_NAME).toBe("main.c");
  });

  it("drops a persisted buffer name that is not a non-empty string", async () => {
    window.localStorage.setItem(KEY, JSON.stringify({ state: { code: "int main(){}", stdin: "", presetId: null, sourceName: "", breakpoints: "bad" }, version: 0 }));
    await workspaceStore.persist.rehydrate();
    expect(workspaceStore.getState().sourceName).toBe(DEFAULT_SOURCE_NAME);
    expect(workspaceStore.getState().breakpoints).toEqual([]);
  });
});
