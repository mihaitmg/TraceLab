import { act, render, screen } from "@testing-library/react";
import type { CytoscapeOptions } from "cytoscape";
import { afterEach, describe, expect, it, vi } from "vitest";
import { traceStore } from "../../session/traceStore";
import { snapshot } from "../../test/builders";
import { GraphVisualizer } from "./GraphVisualizer";
import { neighbourShapes } from "./graphModel";

vi.mock("./graphModel", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./graphModel")>();
  return { ...actual, neighbourShapes: vi.fn(actual.neighbourShapes) };
});

const CY_CONTAINER_CLASS = "__________cytoscape_container";

// jsdom has no 2D canvas: run the real Cytoscape headless, but mark the container the
// way its canvas renderer does.
vi.mock("cytoscape", async (importOriginal) => {
  const actual = (await importOriginal<{ default: (options: CytoscapeOptions) => unknown }>()).default;
  return {
    default: (options: CytoscapeOptions) => {
      const container = options.container;
      if (container) container.className = `${container.className} ${CY_CONTAINER_CLASS}`;
      return actual({ ...options, container: null, headless: true, styleEnabled: true });
    },
  };
});

/**
 * Cytoscape adds `__________cytoscape_container` to its container and injects the
 * unlayered rule `.__________cytoscape_container { position: relative; }`. Tailwind v4
 * utilities live in `@layer utilities`, and an unlayered rule always wins over a layered
 * one, so `absolute inset-0` on the container itself silently becomes `relative` with a
 * 0px height: an invisible canvas that receives no pointer events and zooms around y = 0.
 */
describe("GraphVisualizer canvas mount", () => {
  it("sizes the Cytoscape container independently of its position property", () => {
    render(<GraphVisualizer />);
    const container = screen.getByTestId("graph-canvas");
    expect(container.classList).toContain(CY_CONTAINER_CLASS);
    const classes = [...container.classList];
    expect(classes).toEqual(expect.arrayContaining(["h-full", "w-full"]));
    expect(classes.filter((c) => /^(absolute|fixed|static|sticky|inset-|top-|bottom-|left-|right-)/.test(c))).toEqual([]);

    const frame = container.parentElement;
    expect(frame).not.toBeNull();
    expect(frame?.classList).toContain("absolute");
    expect(frame?.classList).toContain("inset-0");
    expect(frame?.className).not.toContain(CY_CONTAINER_CLASS);
  });
});

describe("GraphVisualizer store subscription", () => {
  afterEach(() => {
    act(() => {
      traceStore.setState({ frames: [], cursor: 0 });
    });
    vi.mocked(neighbourShapes).mockClear();
  });

  it("ignores streamed frames outside its five-step window", () => {
    act(() => {
      traceStore.setState({ frames: [snapshot(0), snapshot(1), snapshot(2), snapshot(3)], cursor: 0 });
    });
    render(<GraphVisualizer />);
    const calls = vi.mocked(neighbourShapes).mock.calls.length;
    expect(calls).toBeGreaterThan(0);

    act(() => {
      traceStore.setState((s) => ({ frames: s.frames.concat([snapshot(4), snapshot(5)]) }));
    });
    expect(vi.mocked(neighbourShapes).mock.calls.length).toBe(calls);

    // A frame entering the window is a real neighbour change.
    act(() => {
      traceStore.setState({ cursor: 1 });
    });
    expect(vi.mocked(neighbourShapes).mock.calls.length).toBeGreaterThan(calls);
  });
});
