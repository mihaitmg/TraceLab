import { fireEvent, render } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { useEscapeKey } from "./useDismiss";

function Layer({ open, onEscape }: { open: boolean; onEscape: () => void }) {
  useEscapeKey(open, onEscape);
  return null;
}

const escape = () => fireEvent.keyDown(document, { key: "Escape" });

describe("useEscapeKey", () => {
  it("closes only the most recently opened layer on each Escape", () => {
    const below = vi.fn();
    const above = vi.fn();
    const { rerender } = render(
      <>
        <Layer open onEscape={below} />
        <Layer open={false} onEscape={above} />
      </>,
    );
    rerender(
      <>
        <Layer open onEscape={below} />
        <Layer open onEscape={above} />
      </>,
    );
    escape();
    expect(above).toHaveBeenCalledTimes(1);
    expect(below).not.toHaveBeenCalled();

    rerender(
      <>
        <Layer open onEscape={below} />
        <Layer open={false} onEscape={above} />
      </>,
    );
    escape();
    expect(below).toHaveBeenCalledTimes(1);
    expect(above).toHaveBeenCalledTimes(1);
  });

  it("puts a layer that opens again back on top, whatever its place in the tree", () => {
    const first = vi.fn();
    const second = vi.fn();
    const { rerender } = render(
      <>
        <Layer open={false} onEscape={first} />
        <Layer open onEscape={second} />
      </>,
    );
    rerender(
      <>
        <Layer open onEscape={first} />
        <Layer open onEscape={second} />
      </>,
    );
    escape();
    expect(first).toHaveBeenCalledTimes(1);
    expect(second).not.toHaveBeenCalled();
  });

  it("ignores other keys and does nothing once every layer is closed", () => {
    const onEscape = vi.fn();
    const { rerender } = render(<Layer open onEscape={onEscape} />);
    fireEvent.keyDown(document, { key: "Enter" });
    rerender(<Layer open={false} onEscape={onEscape} />);
    escape();
    expect(onEscape).not.toHaveBeenCalled();
  });
});
