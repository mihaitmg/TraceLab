import { act, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { traceStore } from "../../session/traceStore";
import { completed, snapshot } from "../../test/builders";
import { StatusPill } from "./StatusPill";

afterEach(() => {
  act(() => {
    traceStore.getState().reset();
  });
});

const frames = [snapshot(0), snapshot(1), snapshot(2)];

describe("StatusPill", () => {
  it("names an imported recording and its length", () => {
    act(() => {
      traceStore.setState({ status: "completed", origin: "import", frames, completion: completed(3) });
    });
    render(<StatusPill />);
    expect(screen.getByRole("status")).toHaveTextContent("Imported · 3 steps");
  });

  it("adds the signal an imported run died of", () => {
    act(() => {
      traceStore.setState({ status: "completed", origin: "import", frames, completion: completed(3, { signal: "SIGSEGV" }) });
    });
    render(<StatusPill />);
    expect(screen.getByRole("status")).toHaveTextContent("Imported · 3 steps · SIGSEGV");
  });

  it("reads Finished for a live run", () => {
    act(() => {
      traceStore.setState({ status: "completed", origin: "live", frames, completion: completed(3) });
    });
    render(<StatusPill />);
    expect(screen.getByRole("status")).toHaveTextContent("Finished · 3 steps");
  });
});
