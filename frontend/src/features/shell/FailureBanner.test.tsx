import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { createFakeSocket, FakeSocket } from "../../test/fakeSocket";
import { snapshot } from "../../test/builders";
import { openTrace } from "../../api/traceClient";
import { failureFromEvent, traceStore } from "../../session/traceStore";
import { FailureBanner } from "./FailureBanner";

afterEach(() => {
  act(() => {
    traceStore.getState().reset();
  });
});

const MISMATCH = "Backend wire schema v3 does not match frontend v4 — restart the backend server";

describe("FailureBanner", () => {
  it("shows a stale backend as a warning with the mismatch and a retry", () => {
    act(() => {
      traceStore.setState({ status: "failed", failure: failureFromEvent({ event: "error", error_type: "SchemaMismatch", detail: MISMATCH }) });
    });
    render(<FailureBanner />);

    const banner = screen.getByRole("alert");
    expect(banner).toHaveTextContent(MISMATCH);
    expect(banner).toHaveAttribute("data-tone", "warning");
    expect(screen.getByRole("button", { name: /retry/i })).toBeInTheDocument();
  });

  it("renders a schema mismatch reported by a real connection without crashing", () => {
    FakeSocket.reset();
    const failures: unknown[] = [];
    const connection = openTrace(
      { action: "start", code: "int main(void){return 0;}", stdin: null, trace_mode: "into" },
      {
        onEvent: (event) => {
          failures.push(event);
          act(() => {
            traceStore.setState({ status: "failed", failure: failureFromEvent(event) });
          });
        },
      },
      { url: "ws://test/ws/trace", createSocket: createFakeSocket },
    );
    render(<FailureBanner />);
    const socket = FakeSocket.last();
    socket.open();
    socket.emit({ ...snapshot(0), schema_version: 3 });

    expect(connection.isActive).toBe(false);
    expect(failures).toHaveLength(1);
    expect(screen.getByRole("alert")).toHaveTextContent(MISMATCH);
  });

  it("shows an import failure as a warning that cannot be retried", () => {
    act(() => {
      traceStore.getState().reportImportFailure("This file is not valid JSON.");
    });
    render(<FailureBanner />);
    const banner = screen.getByRole("alert");
    expect(banner).toHaveAttribute("data-tone", "warning");
    expect(banner).toHaveTextContent("Could not import the recording");
    expect(banner).toHaveTextContent("This file is not valid JSON.");
    expect(screen.queryByRole("button", { name: /retry/i })).not.toBeInTheDocument();
  });

  it("keeps runtime failures in the error tone", () => {
    act(() => {
      traceStore.setState({ status: "failed", failure: failureFromEvent({ event: "error", error_type: "StepTimeout", detail: "stuck" }) });
    });
    render(<FailureBanner />);
    expect(screen.getByRole("alert")).toHaveAttribute("data-tone", "error");
    fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
