import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { DEMO_AUDIT_TITLE } from "../demo/demoCopy";
import { VisualizerPanel } from "./VisualizerPanel";

vi.mock("../../lib/demoMode", () => ({ IS_DEMO_MODE: true, REPOSITORY_URL: "https://example.test/TraceLab" }));

describe("VisualizerPanel in the static demo", () => {
  it("explains why the memory audit needs the backend", () => {
    render(<VisualizerPanel />);
    fireEvent.click(screen.getByRole("tab", { name: /Memory audit/ }));

    expect(screen.getByText(DEMO_AUDIT_TITLE)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Quickstart/ })).toHaveAttribute("href", "https://example.test/TraceLab#quickstart");
    expect(screen.queryByRole("button", { name: /Run audit/ })).not.toBeInTheDocument();
  });
});
