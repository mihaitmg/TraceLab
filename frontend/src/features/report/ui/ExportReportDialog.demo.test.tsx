import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { traceStore } from "../../../session/traceStore";
import { workspaceStore } from "../../../session/workspaceStore";
import { snapshot } from "../testing/fixtures";
import { ExportReportButton } from "./ExportReportButton";

vi.mock("../../../lib/demoMode", () => ({ IS_DEMO_MODE: true, REPOSITORY_URL: "https://example.test/TraceLab" }));

const CODE = "int main(void) { return 0; }\n";

afterEach(() => {
  traceStore.getState().reset();
});

describe("ExportReportDialog in the static demo", () => {
  it("exports the loaded replay and marks the Valgrind sections as needing the backend", async () => {
    workspaceStore.setState({ code: CODE, stdin: "" });
    traceStore.setState({
      status: "completed",
      frames: [snapshot(1, 1)],
      terminal: { event: "completed", total_steps: 1, exit_code: 0, signal: null, stdout_delta: null, heap_exit: null, window: null },
      lastRequest: { action: "start", code: CODE, stdin: null, trace_mode: "into" },
    });
    render(<ExportReportButton />);
    fireEvent.click(screen.getByRole("button", { name: "Export report" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByTestId("badge-trace")).toHaveTextContent("Ready");
    for (const [id, name] of [
      ["audit", "Memory audit (Memcheck)"],
      ["profile", "CPU & cache (Callgrind)"],
    ] as const) {
      expect(within(dialog).getByTestId(`badge-${id}`)).toHaveTextContent("Needs backend");
      expect(within(dialog).getByRole("checkbox", { name })).toBeDisabled();
    }
    expect(within(dialog).getByRole("radio", { name: "SARIF" })).toBeDisabled();
    expect(within(dialog).getByRole("button", { name: "Export" })).toBeEnabled();
  });
});
