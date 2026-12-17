import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Splitter } from "./Splitter";

function mount(width: number) {
  const onResize = vi.fn();
  const view = render(
    <div data-testid="parent">
      <Splitter onResize={onResize} label="Resize panes" />
    </div>,
  );
  vi.spyOn(screen.getByTestId("parent"), "getBoundingClientRect").mockReturnValue(new DOMRect(100, 0, width, 50));
  return { onResize, handle: screen.getByRole("separator", { name: "Resize panes" }), unmount: view.unmount };
}

describe("Splitter", () => {
  beforeEach(() => {
    // jsdom has no pointer capture.
    HTMLElement.prototype.setPointerCapture = vi.fn();
  });
  afterEach(() => {
    document.body.style.cursor = "";
  });

  it("reports the pointer as a fraction of the parent while dragging", () => {
    const { onResize, handle } = mount(400);
    fireEvent.pointerDown(handle, { pointerId: 1 });
    expect(document.body.style.cursor).toBe("col-resize");
    fireEvent.pointerMove(handle, { clientX: 200 });
    expect(onResize).toHaveBeenLastCalledWith(0.25);
    fireEvent.pointerUp(handle);
    fireEvent.pointerMove(handle, { clientX: 300 });
    expect(onResize).toHaveBeenCalledTimes(1);
    expect(document.body.style.cursor).toBe("");
  });

  it.each(["pointerCancel", "lostPointerCapture"] as const)("ends the drag on %s", (ending) => {
    const { onResize, handle } = mount(400);
    fireEvent.pointerDown(handle, { pointerId: 1 });
    fireEvent[ending](handle);
    fireEvent.pointerMove(handle, { clientX: 300 });
    expect(onResize).not.toHaveBeenCalled();
    expect(document.body.style.cursor).toBe("");
  });

  it("ends a drag still in progress when it unmounts", () => {
    const { onResize, handle, unmount } = mount(400);
    fireEvent.pointerDown(handle, { pointerId: 1 });
    unmount();
    fireEvent.pointerMove(handle, { clientX: 300 });
    expect(onResize).not.toHaveBeenCalled();
    expect(document.body.style.cursor).toBe("");
  });

  it("ignores a drag while the parent has no width", () => {
    const { onResize, handle } = mount(0);
    fireEvent.pointerDown(handle, { pointerId: 1 });
    fireEvent.pointerMove(handle, { clientX: 300 });
    expect(onResize).not.toHaveBeenCalled();
    expect(document.body.style.cursor).toBe("");
  });
});
