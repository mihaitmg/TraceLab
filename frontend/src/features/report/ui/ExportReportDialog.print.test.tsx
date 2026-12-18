import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { workspaceStore } from "../../../session/workspaceStore";
import { ExportReportButton } from "./ExportReportButton";

vi.mock("../run/deliver", () => ({ deliver: vi.fn(() => Promise.resolve()), printHtml: vi.fn() }));

const { printHtml } = await import("../run/deliver");
const CODE = "int main(void) { return 0; }\n";

beforeEach(() => {
  workspaceStore.setState({ code: CODE, stdin: "", sourceName: "main.c", window: null });
});

afterEach(() => {
  vi.mocked(printHtml).mockReset();
});

async function exportPdf() {
  render(<ExportReportButton />);
  fireEvent.click(screen.getByRole("button", { name: "Export report" }));
  const dialog = await screen.findByRole("dialog");
  fireEvent.click(within(dialog).getByRole("button", { name: "Export" }));
  await within(dialog).findByRole("button", { name: "Print / Save PDF" });
  return dialog;
}

describe("ExportReportDialog print again", () => {
  it("shows why printing again failed and keeps the report to retry", async () => {
    vi.mocked(printHtml).mockRejectedValueOnce(new Error("The print frame did not load."));
    const dialog = await exportPdf();
    fireEvent.click(within(dialog).getByRole("button", { name: "Print / Save PDF" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Printing failed: The print frame did not load.");
    expect(printHtml).toHaveBeenCalledOnce();
    expect(within(dialog).getByRole("button", { name: "Print / Save PDF" })).toBeInTheDocument();
  });

  it("clears the print error once printing again succeeds", async () => {
    vi.mocked(printHtml).mockRejectedValueOnce(new Error("The print frame did not load.")).mockResolvedValueOnce(undefined);
    const dialog = await exportPdf();
    fireEvent.click(within(dialog).getByRole("button", { name: "Print / Save PDF" }));
    await within(dialog).findByRole("alert");
    fireEvent.click(within(dialog).getByRole("button", { name: "Print / Save PDF" }));
    await vi.waitFor(() => {
      expect(within(dialog).queryByRole("alert")).toBeNull();
    });
    expect(printHtml).toHaveBeenCalledTimes(2);
  });

  it("opens one print dialog however often the button is clicked while it is pending", async () => {
    let finish: () => void = () => undefined;
    vi.mocked(printHtml).mockReturnValueOnce(new Promise<void>((resolve) => (finish = resolve))).mockResolvedValue(undefined);
    const dialog = await exportPdf();
    const button = within(dialog).getByRole("button", { name: "Print / Save PDF" });
    fireEvent.click(button);
    fireEvent.click(button);
    expect(printHtml).toHaveBeenCalledOnce();
    finish();
    await vi.waitFor(() => {
      fireEvent.click(button);
      expect(printHtml).toHaveBeenCalledTimes(2);
    });
  });

  it("clears the last print error as soon as printing is retried", async () => {
    vi.mocked(printHtml).mockRejectedValueOnce(new Error("The print frame did not load.")).mockReturnValueOnce(new Promise<void>(() => undefined));
    const dialog = await exportPdf();
    fireEvent.click(within(dialog).getByRole("button", { name: "Print / Save PDF" }));
    await within(dialog).findByRole("alert");
    fireEvent.click(within(dialog).getByRole("button", { name: "Print / Save PDF" }));
    await vi.waitFor(() => {
      expect(within(dialog).queryByRole("alert")).toBeNull();
    });
  });
});
