import { act, render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { editorStore } from "../../session/editorStore";
import { profileStore } from "../../session/profileStore";
import { traceStore } from "../../session/traceStore";
import { workspaceStore } from "../../session/workspaceStore";
import { snapshot } from "../../test/builders";
import { costs, lineCost, profileOf } from "../../test/profileFixtures";
import type { CodeEditorProps } from "./CodeEditor";

const seen = vi.hoisted(() => ({ heat: [] as CodeEditorProps["heat"] }));

vi.mock("./CodeEditor", () => ({
  CodeEditor: (props: CodeEditorProps) => {
    seen.heat = props.heat;
    return null;
  },
}));
vi.mock("./coverage", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./coverage")>();
  return { ...actual, lineHeat: vi.fn(actual.lineHeat) };
});

const { lineHeat } = await import("./coverage");
const { EditorPane } = await import("./EditorPane");

const CODE = "int main(void) {\n    return 0;\n}\n";

function profileOnScreen() {
  const result = profileOf({ totals: costs({ ir: 100 }), lines: [lineCost({ line: 2, self_cost: costs({ ir: 80 }) })] });
  profileStore.setState({ status: "done", result, source: { code: CODE, stdin: "", simulateCache: false, bindNow: true }, failure: null, durationMs: 1 });
}

afterEach(() => {
  act(() => {
    traceStore.getState().reset();
    profileStore.getState().clear();
    editorStore.getState().setHeatAvailable("cpu", false);
    editorStore.getState().setHeatMode("execution");
  });
  vi.mocked(lineHeat).mockClear();
});

describe("EditorPane", () => {
  it("draws execution heat from the recording by default", () => {
    act(() => {
      workspaceStore.getState().setCode(CODE);
      traceStore.setState({ frames: [snapshot(0, { line: 2, source_file: workspaceStore.getState().sourceName })] });
    });
    render(<EditorPane onShortcut={() => undefined} />);
    expect(seen.heat.map((cell) => cell.line)).toEqual([2]);
  });

  it("works out no execution heat while CPU heat is drawn, and again once it goes stale", () => {
    act(() => {
      workspaceStore.getState().setCode(CODE);
      profileOnScreen();
    });
    render(<EditorPane onShortcut={() => undefined} />);
    act(() => {
      editorStore.getState().setHeatMode("cpu");
    });
    vi.mocked(lineHeat).mockClear();

    act(() => {
      traceStore.setState({ frames: [snapshot(0, { line: 2 }), snapshot(1, { line: 3 })] });
    });
    expect(lineHeat).not.toHaveBeenCalled();
    expect(seen.heat).toEqual([expect.objectContaining({ line: 2 })]);

    act(() => {
      workspaceStore.getState().setCode(`${CODE}// edited\n`);
    });
    expect(lineHeat).toHaveBeenCalled();
  });
});
