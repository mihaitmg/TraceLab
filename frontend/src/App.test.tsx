import { act, fireEvent, render, screen } from "@testing-library/react";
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

  it("opens the call stack and locals in a drawer below the lg breakpoint", () => {
    render(<App />);
    const toggle = screen.getByRole("button", { name: "Call stack & locals" });
    expect(toggle).toHaveClass("lg:hidden");
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    const dock = document.getElementById(toggle.getAttribute("aria-controls")!)!;
    // Always a column at lg and up; hidden below it until the toggle opens it.
    expect(dock).toHaveClass("hidden", "lg:block");

    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(dock).not.toHaveClass("hidden");
    expect(dock).toHaveClass("absolute", "lg:static");

    fireEvent.keyDown(document, { key: "Escape" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(dock).toHaveClass("hidden");
  });

  it("closes the drawer once the window widens to lg, and leaves it closed when it narrows again", () => {
    const listeners: ((event: { matches: boolean }) => void)[] = [];
    const query = vi.fn((media: string) => ({
      matches: false,
      media,
      addEventListener: (_type: "change", listener: (event: { matches: boolean }) => void) => {
        listeners.push(listener);
      },
      removeEventListener: (_type: "change", listener: (event: { matches: boolean }) => void) => {
        listeners.splice(listeners.indexOf(listener), 1);
      },
    }));
    vi.stubGlobal("matchMedia", query);
    try {
      const { unmount } = render(<App />);
      expect(query).toHaveBeenCalledWith("(min-width: 1024px)");
      const toggle = screen.getByRole("button", { name: "Call stack & locals" });
      fireEvent.click(toggle);
      expect(toggle).toHaveAttribute("aria-expanded", "true");

      act(() => {
        for (const listener of [...listeners]) listener({ matches: true });
      });
      expect(toggle).toHaveAttribute("aria-expanded", "false");
      act(() => {
        for (const listener of [...listeners]) listener({ matches: false });
      });
      expect(toggle).toHaveAttribute("aria-expanded", "false");

      unmount();
      expect(listeners).toHaveLength(0);
    } finally {
      vi.unstubAllGlobals();
    }
  });
});
