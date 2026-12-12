import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { DEMO_WINDOW_HINT } from "../demo/demoCopy";
import { RecordingWindowControl } from "./RecordingWindowControl";

vi.mock("../../lib/demoMode", () => ({
  IS_DEMO_MODE: true,
  REPOSITORY_URL: "https://example.test/TraceLab",
}));

describe("RecordingWindowControl in the static demo", () => {
  it("is disabled with the demo reason", () => {
    render(<RecordingWindowControl />);
    const button = screen.getByRole("button", { name: "Window" });
    expect(button).toHaveProperty("disabled", true);
    expect(button.title).toBe(DEMO_WINDOW_HINT);
    expect(button.parentElement?.title).toBe(DEMO_WINDOW_HINT);
  });
});
