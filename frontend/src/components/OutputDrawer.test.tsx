import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { OutputDrawer } from "./OutputDrawer";

const header = () => screen.getByRole("button", { name: /Program output/ });

describe("OutputDrawer", () => {
  it("opens and closes its text", () => {
    render(<OutputDrawer title="Program output" text="hello" />);
    expect(header()).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(header());
    expect(header()).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("hello")).toBeInTheDocument();
  });

  it("reads collapsed while empty, and opens again when text returns", () => {
    const view = render(<OutputDrawer title="Program output" text="hello" />);
    fireEvent.click(header());
    view.rerender(<OutputDrawer title="Program output" text="" />);
    expect(header()).toBeDisabled();
    expect(header()).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByText("(empty)")).toBeInTheDocument();
    // The user's choice to keep it open stands for the next run that prints.
    view.rerender(<OutputDrawer title="Program output" text="again" />);
    expect(header()).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("again")).toBeInTheDocument();
  });
});
