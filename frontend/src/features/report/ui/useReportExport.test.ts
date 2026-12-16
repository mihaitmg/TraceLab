import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { auditStore } from "../../../session/auditStore";
import { profileStore } from "../../../session/profileStore";
import { traceStore } from "../../../session/traceStore";
import { workspaceStore } from "../../../session/workspaceStore";
import { snapshot } from "../testing/fixtures";
import { useReportExport } from "./useReportExport";

const CODE = "int main(void) { return 0; }\n";

function renderCounted() {
  let renders = 0;
  const hook = renderHook(() => {
    renders++;
    return useReportExport();
  });
  return { hook, renders: () => renders };
}

afterEach(() => {
  traceStore.getState().reset();
  auditStore.getState().clear();
  profileStore.getState().clear();
});

describe("useReportExport subscriptions", () => {
  it("does not re-render when the session changes in ways no section status reads", () => {
    workspaceStore.setState({ code: CODE, stdin: "", window: null, breakpoints: [] });
    traceStore.setState({ status: "completed", frames: [snapshot(1, 1), snapshot(2, 1)], cursor: 0, lastRequest: { action: "start", code: CODE, stdin: null, trace_mode: "into" } });
    const { hook, renders } = renderCounted();
    const before = renders();
    act(() => {
      traceStore.setState({ cursor: 1 });
      traceStore.setState({ playing: true, speedMs: 120 });
      traceStore.setState({ selectedFrame: null, retry: null });
      workspaceStore.setState({ breakpoints: [{ file: "main.c", line: 1 }] });
    });
    expect(renders()).toBe(before);
    expect(hook.result.current.statuses.trace).toEqual({ kind: "ready", partial: null });
  });

  it("re-renders when a field a section status reads changes", () => {
    workspaceStore.setState({ code: CODE, stdin: "", window: null });
    const { hook, renders } = renderCounted();
    const before = renders();
    act(() => {
      workspaceStore.setState({ stdin: "42\n" });
    });
    expect(renders()).toBeGreaterThan(before);
    expect(hook.result.current.statuses.trace.kind).toBe("missing");
  });
});
