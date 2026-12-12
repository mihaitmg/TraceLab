import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DEMO_AUDIT_TITLE, DEMO_PROFILE_TITLE } from "../demo/demoCopy";
import { VisualizerPanel } from "./VisualizerPanel";

vi.mock("../../lib/demoMode", () => ({ IS_DEMO_MODE: true, REPOSITORY_URL: "https://example.test/TraceLab" }));

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("VisualizerPanel in the static demo", () => {
  it("explains why the memory audit needs the backend", () => {
    render(<VisualizerPanel />);
    fireEvent.click(screen.getByRole("tab", { name: /Memory audit/ }));

    expect(screen.getByText(DEMO_AUDIT_TITLE)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Quickstart/ })).toHaveAttribute("href", "https://example.test/TraceLab#quickstart");
    expect(screen.queryByRole("button", { name: /Run audit/ })).not.toBeInTheDocument();
  });

  it("explains why CPU profiling needs the backend and never calls it", () => {
    const fetch = vi.fn();
    vi.stubGlobal("fetch", fetch);
    render(<VisualizerPanel />);
    fireEvent.click(screen.getByRole("tab", { name: /CPU & cache/ }));

    expect(screen.getByText(DEMO_PROFILE_TITLE)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Quickstart/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Run profile/ })).not.toBeInTheDocument();
    expect(fetch).not.toHaveBeenCalled();
  });
});
