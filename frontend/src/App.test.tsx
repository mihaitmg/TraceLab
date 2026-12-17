import { act, render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { traceStore } from "./session/traceStore";
import { snapshot } from "./test/builders";

const renders = vi.hoisted(() => ({ visualizer: 0 }));

// The panes are stubbed: the test counts how often the shell re-renders them.
vi.mock("./features/visualizer/VisualizerPanel", () => ({
  VisualizerPanel: () => {
    renders.visualizer += 1;
    return null;
  },
}));
vi.mock("./features/inspector/Inspector", () => ({ Inspector: () => null }));
vi.mock("./features/editor/CodeEditor", () => ({ CodeEditor: () => null }));

const { App } = await import("./App");

afterEach(() => {
  act(() => {
    traceStore.getState().reset();
  });
});

describe("App", () => {
  it("does not re-render the shell while frames stream in", () => {
    act(() => {
      traceStore.setState({ status: "streaming", frames: [snapshot(0)] });
    });
    render(<App />);
    const before = renders.visualizer;

    for (let step = 1; step <= 3; step++) {
      act(() => {
        traceStore.setState((s) => ({ frames: s.frames.concat(snapshot(step)) }));
      });
    }

    expect(renders.visualizer).toBe(before);
  });
});
