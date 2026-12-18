import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { buildRecording, serializeRecording } from "../../api/recording";
import { traceStore } from "../../session/traceStore";
import { workspaceStore } from "../../session/workspaceStore";
import { completed, snapshot } from "../../test/builders";
import { FakeSocket } from "../../test/fakeSocket";
import { runCurrentProgram } from "../controls/runProgram";
import { FailureBanner } from "../shell/FailureBanner";
import { RecordingMenu } from "./RecordingMenu";
import { REPLACE_RUN_MESSAGE } from "./recordingIo";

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

const shorter = { ...rec, frames: rec.frames.slice(0, 2), terminal: completed(2) };

/** A recording file whose read resolves only when the test says so. */
function slowFile(recording: typeof rec): { file: File; finish: () => Promise<void> } {
  let resolve: (body: string) => void = () => undefined;
  const text = new Promise<string>((done) => {
    resolve = done;
  });
  const file = new File([""], "run.tracelab.json", { type: "application/json" });
  Object.defineProperty(file, "text", { value: () => text });
  return {
    file,
    finish: async () => {
      resolve(serializeRecording(recording));
      await act(async () => {
        await text;
      });
    },
  };
}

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

  it("keeps the newer of two overlapping file picks", async () => {
    renderMenu();
    const first = slowFile(rec);
    const second = slowFile(shorter);
    upload(first.file);
    upload(second.file);
    await second.finish();
    await first.finish();
    expect(traceStore.getState().frames).toHaveLength(2);
  });

  it("asks before an import replaces a run started while the file was read", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    renderMenu();
    const slow = slowFile(rec);
    upload(slow.file);
    act(() => {
      traceStore.setState({ status: "streaming" });
    });
    await slow.finish();
    expect(confirm).toHaveBeenCalledWith(REPLACE_RUN_MESSAGE);
    expect(traceStore.getState()).toMatchObject({ status: "streaming", origin: "live" });
    expect(traceStore.getState().frames).toHaveLength(0);
  });

  it("drops a file read that a live trace overtook, even once that trace has finished", async () => {
    vi.stubGlobal("WebSocket", FakeSocket);
    renderMenu();
    const slow = slowFile(rec);
    upload(slow.file);
    act(() => {
      runCurrentProgram();
    });
    act(() => {
      traceStore.setState({ status: "completed", frames: [snapshot(0)], completion: completed(1) });
    });
    await slow.finish();
    expect(traceStore.getState()).toMatchObject({ status: "completed", origin: "live" });
    expect(traceStore.getState().frames).toHaveLength(1);
    vi.unstubAllGlobals();
    FakeSocket.reset();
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
