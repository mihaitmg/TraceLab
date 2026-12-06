import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { DEMO_BADGE_TITLE } from "./demoCopy";
import { DemoBadge } from "./DemoBadge";

vi.mock("../../lib/demoMode", () => ({ IS_DEMO_MODE: true, REPOSITORY_URL: "https://example.test/TraceLab" }));

describe("DemoBadge", () => {
  it("links the Quickstart of the configured repository", () => {
    render(<DemoBadge />);

    const link = screen.getByRole("link", { name: /Static demo/ });
    expect(link).toHaveTextContent("Static demo");
    expect(link).toHaveAttribute("href", "https://example.test/TraceLab#quickstart");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link.getAttribute("rel")).toContain("noopener");
    expect(link).toHaveAttribute("title", DEMO_BADGE_TITLE);
  });
});
