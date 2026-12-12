import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { buildRecording, serializeRecording } from "../../api/recording";
import { traceStore } from "../../session/traceStore";
import { workspaceStore } from "../../session/workspaceStore";
import { completed, snapshot } from "../../test/builders";
import { FailureBanner } from "../shell/FailureBanner";
import { RecordingMenu } from "./RecordingMenu";

const CODE = "int main(void) { return 0; }";
const rec = buildRecording({
  sources: [{ name: "main.c", code: CODE }],
  stdin: null,
  presetId: null,
  traceMode: "into",
  window: null,
  status: "completed",
  frames: [snapshot(0), snapshot(1), snapshot(2), snapshot(3)],
  terminal: completed(4),
  now: new Date("2026-12-06T09:05:03Z"),
});

function upload(file: File) {
  fireEvent.change(screen.getByLabelText("Recording file"), { target: { files: [file] } });
}

function renderMenu() {
  render(
    <>
      <FailureBanner />
      <RecordingMenu />
    </>,
  );
}

beforeEach(() => {
  workspaceStore.setState({ code: CODE, stdin: "", presetId: null, sourceName: "main.c", breakpoints: [] });
});

afterEach(() => {
  act(() => {
    traceStore.getState().reset();
  });
  vi.restoreAllMocks();
});

describe("RecordingMenu", () => {
  it("reports a file that is not a recording in the failure banner", async () => {
    renderMenu();
    upload(new File(["hello"], "x.json", { type: "application/json" }));
    const banner = await screen.findByRole("alert");
    expect(banner).toHaveTextContent("Could not import the recording");
    expect(banner).toHaveTextContent("This file is not valid JSON.");
    expect(traceStore.getState().frames).toHaveLength(0);
  });

  it("loads an uploaded recording", async () => {
    renderMenu();
    upload(new File([serializeRecording(rec)], "run.tracelab.json", { type: "application/json" }));
    await waitFor(() => {
      expect(traceStore.getState().frames).toHaveLength(4);
    });
    expect(traceStore.getState().origin).toBe("import");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("offers export only once a finished recording exists", () => {
    renderMenu();
    const exportButton = screen.getByRole("button", { name: "Export recording" });
    expect(exportButton).toBeDisabled();
    act(() => {
      traceStore.getState().load(rec);
    });
    expect(exportButton).toBeEnabled();
  });

  it("opens the file picker from the import button, never during a live run", () => {
    const pick = vi.spyOn(HTMLInputElement.prototype, "click").mockImplementation(() => undefined);
    renderMenu();
    fireEvent.click(screen.getByRole("button", { name: "Import recording" }));
    expect(pick).toHaveBeenCalledOnce();
    act(() => {
      traceStore.setState({ status: "streaming" });
    });
    expect(screen.getByRole("button", { name: "Import recording" })).toBeDisabled();
  });
});
