import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { DEMO_STDIN_HINT, DEMO_STDIN_PLACEHOLDER } from "../demo/demoCopy";
import { IoDrawer } from "./IoDrawer";

vi.mock("../../lib/demoMode", () => ({ IS_DEMO_MODE: true, REPOSITORY_URL: "https://example.test/TraceLab" }));

describe("IoDrawer in the static demo", () => {
  it("shows the recorded stdin read-only", () => {
    render(<IoDrawer />);
    fireEvent.click(screen.getByRole("button", { name: /Input \(stdin\)/ }));

    const stdin = screen.getByRole("textbox");
    expect(stdin).toHaveAttribute("readonly");
    expect(stdin).toHaveAttribute("title", DEMO_STDIN_HINT);
    expect(stdin).toHaveAttribute("placeholder", DEMO_STDIN_PLACEHOLDER);
  });
});
