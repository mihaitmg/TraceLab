import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { editorStore } from "../../session/editorStore";
import { HeatModeToggle } from "./HeatModeToggle";

afterEach(() => {
  act(() => {
    editorStore.getState().setAllocationsAvailable(false);
  });
});

describe("HeatModeToggle", () => {
  it("toggle disables Allocations with its reason", () => {
    render(<HeatModeToggle allocationsAvailable={false} unavailableReason="Run the Memory audit on this code to see allocation heat" />);
    const allocations = screen.getByRole("radio", { name: "Allocations" });
    expect(allocations).toBeDisabled();
    expect(allocations).toHaveAttribute("title", "Run the Memory audit on this code to see allocation heat");
    expect(screen.getByRole("radio", { name: "Steps" })).toBeChecked();
  });

  it("toggle switches the heat source", () => {
    act(() => {
      editorStore.getState().setAllocationsAvailable(true);
    });
    render(<HeatModeToggle allocationsAvailable unavailableReason="" />);
    fireEvent.click(screen.getByRole("radio", { name: "Allocations" }));
    expect(editorStore.getState().heatMode).toBe("allocations");
    expect(screen.getByRole("radio", { name: "Allocations" })).toBeChecked();
    fireEvent.click(screen.getByRole("radio", { name: "Steps" }));
    expect(editorStore.getState().heatMode).toBe("execution");
    expect(screen.getByRole("radiogroup", { name: "Heat" })).toBeInTheDocument();
  });
});
