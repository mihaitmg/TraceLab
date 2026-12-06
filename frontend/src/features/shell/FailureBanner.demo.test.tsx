import { act, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { traceStore } from "../../session/traceStore";
import { FailureBanner } from "./FailureBanner";

vi.mock("../../lib/demoMode", () => ({ IS_DEMO_MODE: true, REPOSITORY_URL: "https://example.test/TraceLab" }));

afterEach(() => {
  act(() => {
    traceStore.getState().reset();
  });
});

describe("FailureBanner in the static demo", () => {
  it("offers no Retry, which would open a trace socket", () => {
    act(() => {
      traceStore.setState({ failure: { kind: "connection", errorType: "ServerUnreachable", title: "Server unreachable", detail: "No backend." } });
    });
    render(<FailureBanner />);

    expect(screen.getByRole("alert")).toHaveTextContent("Server unreachable");
    expect(screen.queryByRole("button", { name: /Retry/ })).not.toBeInTheDocument();
  });
});
