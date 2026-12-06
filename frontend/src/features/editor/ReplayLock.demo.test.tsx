import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { DEMO_EDIT_HINT } from "../demo/demoCopy";
import { ReplayLock } from "./ReplayLock";

vi.mock("../../lib/demoMode", () => ({ IS_DEMO_MODE: true, REPOSITORY_URL: "https://example.test/TraceLab" }));

describe("ReplayLock in the static demo", () => {
  it("disables Edit source and explains why", () => {
    render(<ReplayLock live={false} onEdit={vi.fn()} />);

    const edit = screen.getByRole("button", { name: /Edit source/ });
    expect(edit).toBeDisabled();
    expect(edit.parentElement).toHaveAttribute("title", DEMO_EDIT_HINT);
  });
});
