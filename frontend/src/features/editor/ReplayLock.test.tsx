import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ReplayLock } from "./ReplayLock";

describe("ReplayLock", () => {
  it("marks the editor as a replay and unlocks it on Edit source", () => {
    const onEdit = vi.fn();
    render(<ReplayLock live={false} onEdit={onEdit} />);

    expect(screen.getByText("Replay")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Edit source/ }));

    expect(onEdit).toHaveBeenCalledOnce();
  });

  it("keeps the source locked while a trace is recording", () => {
    render(<ReplayLock live onEdit={vi.fn()} />);

    expect(screen.getByRole("button", { name: /Edit source/ })).toBeDisabled();
  });
});
