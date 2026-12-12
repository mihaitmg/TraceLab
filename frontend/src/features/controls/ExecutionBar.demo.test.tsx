import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { buildRecording } from "../../api/recording";
import { findPreset } from "../../presets";
import { traceStore } from "../../session/traceStore";
import { workspaceStore } from "../../session/workspaceStore";
import { completed, snapshot } from "../../test/builders";
import { DEMO_LOAD_REPLAY_LABEL, DEMO_RUN_HINT, DEMO_TRACE_MODE_HINT } from "../demo/demoCopy";
import { demoStore, loadDemoPreset } from "../demo/demoLoader";
import { ExecutionBar } from "./ExecutionBar";

vi.mock("../../lib/demoMode", () => ({ IS_DEMO_MODE: true, REPOSITORY_URL: "https://example.test/TraceLab" }));
vi.mock("../demo/demoLoader", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../demo/demoLoader")>()),
  loadDemoPreset: vi.fn(() => Promise.resolve()),
}));

const PRESET = "avl-rotations";

function loadReplay() {
  const code = findPreset(PRESET)?.code ?? "";
  act(() => {
    demoStore.setState({ status: "ready", presetId: PRESET });
    traceStore.getState().load(
      buildRecording({
        sources: [{ name: "main.c", code }],
        stdin: null,
        presetId: PRESET,
        traceMode: "into",
        window: null,
        status: "completed",
        frames: [snapshot(0), snapshot(1), snapshot(2)],
        terminal: completed(3),
        now: new Date("2026-12-06T00:00:00Z"),
      }),
    );
  });
}

beforeEach(() => {
  workspaceStore.getState().loadPreset(PRESET);
});

afterEach(() => {
  act(() => {
    traceStore.getState().reset();
    demoStore.setState({ status: "idle", presetId: null });
  });
  vi.mocked(loadDemoPreset).mockClear();
});

describe("ExecutionBar in the static demo", () => {
  it("disables Run with the backend hint when a replay is loaded", () => {
    loadReplay();
    render(<ExecutionBar onRun={vi.fn()} />);

    const run = screen.getByRole("button", { name: "Run" });
    expect(run).toBeDisabled();
    expect(run.parentElement).toHaveAttribute("title", DEMO_RUN_HINT);
    expect(screen.queryByRole("button", { name: DEMO_LOAD_REPLAY_LABEL })).not.toBeInTheDocument();
  });

  it("offers Load replay when no trace is loaded", () => {
    act(() => {
      demoStore.setState({ status: "failed", presetId: PRESET });
    });
    render(<ExecutionBar onRun={vi.fn()} />);

    fireEvent.click(screen.getByRole("button", { name: DEMO_LOAD_REPLAY_LABEL }));

    expect(loadDemoPreset).toHaveBeenCalledWith(PRESET);
  });

  it("hides Load replay while loading", () => {
    act(() => {
      demoStore.setState({ status: "loading", presetId: PRESET });
    });
    render(<ExecutionBar onRun={vi.fn()} />);

    expect(screen.queryByRole("button", { name: DEMO_LOAD_REPLAY_LABEL })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Run" })).toBeDisabled();
  });

  it("disables the trace-mode dropdown", () => {
    loadReplay();
    render(<ExecutionBar onRun={vi.fn()} />);

    const mode = screen.getByRole("button", { name: "Trace granularity" });
    expect(mode).toBeDisabled();
    expect(mode.parentElement?.closest("[title]")).toHaveAttribute("title", DEMO_TRACE_MODE_HINT);
  });

  it("keeps Export and Import enabled for a loaded recording", () => {
    loadReplay();
    render(<ExecutionBar onRun={vi.fn()} />);

    expect(screen.getByRole("button", { name: /Export recording/ })).toBeEnabled();
    expect(screen.getByRole("button", { name: /Import recording/ })).toBeEnabled();
    expect(screen.getByRole("button", { name: /^Step into/ })).toBeEnabled();
  });
});
