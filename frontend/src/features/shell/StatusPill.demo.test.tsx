import { act, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { buildRecording } from "../../api/recording";
import { traceStore } from "../../session/traceStore";
import { completed, snapshot } from "../../test/builders";
import { demoStore } from "../demo/demoLoader";
import { StatusPill } from "./StatusPill";

vi.mock("../../lib/demoMode", () => ({ IS_DEMO_MODE: true, REPOSITORY_URL: "https://example.test/TraceLab" }));

afterEach(() => {
  act(() => {
    traceStore.getState().reset();
    demoStore.setState({ status: "idle", presetId: null });
  });
});

describe("StatusPill in the static demo", () => {
  it("shows the recording download", () => {
    act(() => {
      demoStore.setState({ status: "loading", presetId: "quicksort" });
    });
    render(<StatusPill />);

    expect(screen.getByRole("status")).toHaveTextContent("Loading recording…");
  });

  it("names a loaded example a replay", () => {
    const recording = buildRecording({
      sources: [{ name: "main.c", code: "int main(void) { return 0; }" }],
      stdin: null,
      presetId: null,
      traceMode: "into",
      window: null,
      status: "completed",
      frames: [snapshot(0), snapshot(1), snapshot(2)],
      terminal: completed(3),
      now: new Date("2026-12-06T00:00:00Z"),
    });
    act(() => {
      demoStore.setState({ status: "ready", presetId: "quicksort" });
      traceStore.getState().load(recording);
    });
    render(<StatusPill />);

    expect(screen.getByRole("status")).toHaveTextContent("Replay · 3 steps");
  });
});
