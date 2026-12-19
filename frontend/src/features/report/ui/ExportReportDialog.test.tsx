import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { BackendRequestError } from "../../../api/backendRequest";
import type { AuditResponse, ProfileResponse } from "../../../api/contracts";
import { auditStore } from "../../../session/auditStore";
import { profileStore } from "../../../session/profileStore";
import { traceStore } from "../../../session/traceStore";
import { workspaceStore } from "../../../session/workspaceStore";
import { auditResult } from "../testing/fixtures";
import { ExportReportButton } from "./ExportReportButton";

interface Pending<T> {
  signal: AbortSignal | undefined;
  resolve: (r: T) => void;
  reject: (e: unknown) => void;
}

const audits: Pending<AuditResponse>[] = [];
const profiles: Pending<ProfileResponse>[] = [];

vi.mock("../../../api/auditClient", () => ({
  requestAudit: (_request: unknown, options: { signal?: AbortSignal } = {}) =>
    new Promise((resolve, reject) => {
      audits.push({ signal: options.signal, resolve, reject });
    }),
}));
vi.mock("../../../api/profileClient", () => ({
  requestProfile: (_request: unknown, options: { signal?: AbortSignal } = {}) =>
    new Promise((resolve, reject) => {
      profiles.push({ signal: options.signal, resolve, reject });
    }),
}));
vi.mock("../../../lib/download", () => ({ downloadBlob: vi.fn() }));

const { downloadBlob } = await import("../../../lib/download");
const CODE = "int main(void) { return 0; }\n";

async function openDialog() {
  render(<ExportReportButton />);
  fireEvent.click(screen.getByRole("button", { name: "Export report" }));
  return screen.findByRole("dialog");
}

const settle = () => act(() => new Promise((resolve) => setTimeout(resolve, 0)));

beforeEach(() => {
  audits.length = 0;
  profiles.length = 0;
  workspaceStore.setState({ code: CODE, stdin: "", sourceName: "main.c", window: null });
});

afterEach(() => {
  traceStore.getState().reset();
  auditStore.getState().clear();
  profileStore.getState().clear();
  vi.mocked(downloadBlob).mockClear();
});

describe("ExportReportDialog", () => {
  it("opens from the top bar button and shows each section's status", async () => {
    auditStore.setState({ status: "done", result: auditResult(), source: { code: CODE, stdin: "" } });
    const dialog = await openDialog();
    expect(within(dialog).getByTestId("badge-audit")).toHaveTextContent("Ready");
    expect(within(dialog).getByTestId("badge-trace")).toHaveTextContent("Not run — will run");
    expect(within(dialog).getByTestId("badge-profile")).toHaveTextContent("Not run — will run");
    expect(within(dialog).getByRole("checkbox", { name: "Memory audit (Memcheck)" })).toBeChecked();
    expect(within(dialog).getByRole("checkbox", { name: "CPU & cache (Callgrind)" })).not.toBeChecked();
    expect(within(dialog).getByRole("button", { name: "Export" })).toBeEnabled();
  });

  it("stacks every help note above the dialog's body-level layer", async () => {
    const dialog = await openDialog();
    // Both are portalled to <body>, so their own z-index decides which one paints on top.
    const overlay = dialog.parentElement!;
    expect(overlay.parentElement).toBe(document.body);
    const overlayZ = Number(getComputedStyle(overlay).zIndex);
    expect(Number.isInteger(overlayZ)).toBe(true);
    const triggers = within(dialog).getAllByRole("button", { name: /^About / });
    expect(triggers.length).toBeGreaterThan(5);
    for (const trigger of triggers) {
      fireEvent.mouseEnter(trigger);
      const note = document.getElementById(trigger.getAttribute("aria-describedby")!)!;
      expect(note).toBeVisible();
      expect(note.parentElement).toBe(document.body);
      expect(Number(getComputedStyle(note).zIndex)).toBeGreaterThan(overlayZ);
      fireEvent.mouseLeave(trigger);
    }
  });

  it("marks a stale audit outdated", async () => {
    auditStore.setState({ status: "done", result: auditResult(), source: { code: "older", stdin: "" } });
    const dialog = await openDialog();
    expect(within(dialog).getByTestId("badge-audit")).toHaveTextContent("Outdated — will re-run");
  });

  it("offers to run a section that has not run", async () => {
    const dialog = await openDialog();
    fireEvent.click(within(dialog).getByRole("checkbox", { name: "CPU & cache (Callgrind)" }));
    expect(within(dialog).getByRole("button", { name: "Run missing & Export" })).toBeInTheDocument();
    expect(within(dialog).getByRole("checkbox", { name: "Simulate cache" })).toBeInTheDocument();
  });

  it("enables SARIF only with the memory audit", async () => {
    const dialog = await openDialog();
    const sarif = within(dialog).getByRole("radio", { name: "SARIF" });
    expect(sarif).toBeDisabled();
    fireEvent.click(within(dialog).getByRole("checkbox", { name: "Memory audit (Memcheck)" }));
    expect(sarif).toBeEnabled();
  });

  it("runs a missing audit with progress, then exports", async () => {
    const dialog = await openDialog();
    fireEvent.click(within(dialog).getByRole("checkbox", { name: "Memory audit (Memcheck)" }));
    fireEvent.click(within(dialog).getByRole("radio", { name: "Markdown" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Run missing & Export" }));
    expect(await within(dialog).findByText("1/1 Running memory audit…")).toBeInTheDocument();
    expect(audits).toHaveLength(1);
    // Choices are fixed at click time: the controls lock while the run is in flight.
    expect(within(dialog).getByRole("radio", { name: "HTML" })).toBeDisabled();
    expect(within(dialog).getByRole("checkbox", { name: "Memory audit (Memcheck)" })).toBeDisabled();
    await act(async () => {
      audits[0]?.resolve(auditResult());
      await Promise.resolve();
    });
    await vi.waitFor(() => {
      expect(downloadBlob).toHaveBeenCalledOnce();
    });
    expect(vi.mocked(downloadBlob).mock.calls[0]?.[0]).toMatch(/^tracelab-report-main-\d{8}-\d{6}\.md$/);
    expect(await within(dialog).findByText(/Saved tracelab-report-main/)).toBeInTheDocument();
  });

  it("cancels a run and keeps the dialog open", async () => {
    const dialog = await openDialog();
    fireEvent.click(within(dialog).getByRole("checkbox", { name: "Memory audit (Memcheck)" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Run missing & Export" }));
    await within(dialog).findByText("1/1 Running memory audit…");
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(await within(dialog).findByText("Cancelled")).toBeInTheDocument();
    expect(audits[0]?.signal?.aborted).toBe(true);
    expect(auditStore.getState().status).toBe("idle");
    expect(within(dialog).getByRole("button", { name: "Export remaining sections" })).toBeInTheDocument();
    expect(downloadBlob).not.toHaveBeenCalled();
  });

  it("lists a failed step and still exports the rest", async () => {
    auditStore.setState({ status: "done", result: auditResult(), source: { code: CODE, stdin: "" } });
    const dialog = await openDialog();
    fireEvent.click(within(dialog).getByRole("checkbox", { name: "CPU & cache (Callgrind)" }));
    fireEvent.click(within(dialog).getByRole("radio", { name: "JSON" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Run missing & Export" }));
    await within(dialog).findByText("1/1 Running CPU & cache profile…");
    await act(async () => {
      profiles[0]?.reject(new BackendRequestError("busy", "All workers are busy."));
      await Promise.resolve();
    });
    expect(await within(dialog).findByText(/Server busy: All workers are busy\./)).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Export remaining sections" }));
    await vi.waitFor(() => {
      expect(downloadBlob).toHaveBeenCalledOnce();
    });
    const blob = vi.mocked(downloadBlob).mock.calls[0]?.[1];
    const json = JSON.parse((await blob?.text()) ?? "{}") as { audit: unknown; profile: unknown; failures: { section: string }[] };
    expect(json.audit).not.toBeNull();
    expect(json.profile).toBeNull();
    expect(json.failures.map((f) => f.section)).toEqual(["profile"]);
  });

  it("exports once when Export is clicked twice", async () => {
    const dialog = await openDialog();
    fireEvent.click(within(dialog).getByRole("radio", { name: "Markdown" }));
    const exportButton = within(dialog).getByRole("button", { name: "Export" });
    fireEvent.click(exportButton);
    fireEvent.click(exportButton);
    expect(await within(dialog).findByText(/Saved tracelab-report-main/)).toBeInTheDocument();
    await settle();
    expect(downloadBlob).toHaveBeenCalledOnce();
  });

  it("delivers nothing when the dialog closes while the report is still being built", async () => {
    const dialog = await openDialog();
    fireEvent.click(within(dialog).getByRole("radio", { name: "Markdown" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Export" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await settle();
    await settle();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(downloadBlob).not.toHaveBeenCalled();
  });

  it("offers no remaining export in SARIF when the audit it needs failed", async () => {
    const dialog = await openDialog();
    fireEvent.click(within(dialog).getByRole("checkbox", { name: "Memory audit (Memcheck)" }));
    fireEvent.click(within(dialog).getByRole("radio", { name: "SARIF" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Run missing & Export" }));
    await within(dialog).findByText("1/1 Running memory audit…");
    await act(async () => {
      audits[0]?.reject(new BackendRequestError("busy", "All workers are busy."));
      await Promise.resolve();
    });
    expect(await within(dialog).findByText(/Server busy: All workers are busy\./)).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Export remaining sections" })).toBeNull();
    expect(within(dialog).getByText(/SARIF holds only the memory audit/)).toBeInTheDocument();
  });

  it("offers no remaining export when no selected section finished", async () => {
    const dialog = await openDialog();
    fireEvent.click(within(dialog).getByRole("checkbox", { name: "Source & methodology" }));
    fireEvent.click(within(dialog).getByRole("checkbox", { name: "Memory audit (Memcheck)" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Run missing & Export" }));
    await within(dialog).findByText("1/1 Running memory audit…");
    await act(async () => {
      audits[0]?.reject(new BackendRequestError("busy", "All workers are busy."));
      await Promise.resolve();
    });
    expect(await within(dialog).findByText(/Server busy/)).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Export remaining sections" })).toBeNull();
    expect(within(dialog).getByText(/None of the selected sections finished/)).toBeInTheDocument();
  });

  it("offers no remaining export when a cancel leaves every selected section unfinished", async () => {
    const dialog = await openDialog();
    fireEvent.click(within(dialog).getByRole("checkbox", { name: "Source & methodology" }));
    fireEvent.click(within(dialog).getByRole("checkbox", { name: "Memory audit (Memcheck)" }));
    fireEvent.click(within(dialog).getByRole("checkbox", { name: "CPU & cache (Callgrind)" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Run missing & Export" }));
    await within(dialog).findByText("1/2 Running memory audit…");
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(await within(dialog).findByText(/None of the selected sections finished/)).toBeInTheDocument();
    expect(within(dialog).getAllByText("Cancelled")).toHaveLength(2);
    expect(within(dialog).queryByRole("button", { name: "Export remaining sections" })).toBeNull();
    expect(profiles).toHaveLength(0);
  });

  it("offers no remaining export after the export itself failed", async () => {
    vi.mocked(downloadBlob).mockImplementationOnce(() => {
      throw new Error("Disk full");
    });
    const dialog = await openDialog();
    fireEvent.click(within(dialog).getByRole("radio", { name: "Markdown" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Export" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Export failed: Disk full");
    expect(within(dialog).queryByRole("button", { name: "Export remaining sections" })).toBeNull();
  });

  it("closes on Escape while idle", async () => {
    await openDialog();
    fireEvent.keyDown(document, { key: "Escape" });
    await settle();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("closes an open help note on the first Escape and the dialog on the second", async () => {
    const dialog = await openDialog();
    const trigger = within(dialog).getByRole("button", { name: "About PDF" });
    fireEvent.click(trigger);
    const note = document.getElementById(trigger.getAttribute("aria-describedby")!)!;
    expect(note).toBeVisible();

    fireEvent.keyDown(document, { key: "Escape" });
    await settle();
    expect(note).not.toBeVisible();
    expect(screen.getByRole("dialog")).toBeInTheDocument();

    fireEvent.keyDown(document, { key: "Escape" });
    await settle();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("moves focus into the dialog and gives it back to the trigger on close", async () => {
    render(<ExportReportButton />);
    const trigger = screen.getByRole("button", { name: "Export report" });
    trigger.focus();
    fireEvent.click(trigger);
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toContainElement(document.activeElement as HTMLElement);

    fireEvent.keyDown(document, { key: "Escape" });
    await settle();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });

  it("keeps Tab and Shift+Tab inside the dialog", async () => {
    const dialog = await openDialog();
    const close = within(dialog).getByRole("button", { name: "Close" });
    close.focus();
    fireEvent.keyDown(close, { key: "Tab", shiftKey: true });
    const last = document.activeElement as HTMLElement;
    expect(dialog).toContainElement(last);
    expect(last).not.toBe(close);

    fireEvent.keyDown(last, { key: "Tab" });
    expect(document.activeElement).toBe(close);
  });

  it("disables an appendix while the section it belongs to is off", async () => {
    const dialog = await openDialog();
    const fullTables = within(dialog).getByRole("checkbox", { name: /^Full function & line tables/ });
    const stackTraces = within(dialog).getByRole("checkbox", { name: /^Complete Memcheck stack traces/ });
    const rawLogs = within(dialog).getByRole("checkbox", { name: /^Raw program stdout/ });
    expect(fullTables).toBeDisabled();
    expect(stackTraces).toBeDisabled();
    expect(rawLogs).toBeDisabled();

    fireEvent.click(within(dialog).getByRole("checkbox", { name: "CPU & cache (Callgrind)" }));
    expect(fullTables).toBeEnabled();
    expect(stackTraces).toBeDisabled();
    expect(rawLogs).toBeEnabled();

    fireEvent.click(fullTables);
    fireEvent.click(within(dialog).getByRole("checkbox", { name: "CPU & cache (Callgrind)" }));
    expect(fullTables).toBeDisabled();
    expect(fullTables).not.toBeChecked();
  });

  it("keeps the format it shows once SARIF loses the audit it needs", async () => {
    const dialog = await openDialog();
    const audit = within(dialog).getByRole("checkbox", { name: "Memory audit (Memcheck)" });
    fireEvent.click(audit);
    fireEvent.click(within(dialog).getByRole("radio", { name: "SARIF" }));
    fireEvent.click(audit);
    expect(within(dialog).getByRole("radio", { name: "PDF" })).toBeChecked();

    fireEvent.click(audit);
    expect(within(dialog).getByRole("radio", { name: "PDF" })).toBeChecked();
    expect(within(dialog).getByRole("radio", { name: "SARIF" })).not.toBeChecked();
  });
});
