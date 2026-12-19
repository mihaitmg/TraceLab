import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { InfoTip } from "./InfoTip";
import { LAYER } from "./layers";
import { placeNote } from "./placeNote";

function setup() {
  render(
    <div>
      <InfoTip label="About option">Explains the option.</InfoTip>
      <button type="button">elsewhere</button>
    </div>,
  );
  const button = screen.getByRole("button", { name: "About option" });
  const note = () => document.getElementById(button.getAttribute("aria-describedby")!)!;
  return { button, note };
}

afterEach(() => {
  vi.useRealTimers();
});

describe("InfoTip", () => {
  it("describes its button with a hidden note until opened", () => {
    const { button, note } = setup();
    expect(button).toHaveAttribute("aria-expanded", "false");
    expect(note()).toHaveAttribute("role", "tooltip");
    expect(note()).not.toBeVisible();
    expect(note()).toHaveTextContent("Explains the option.");
  });

  it("puts its note on the tooltip layer, above modal dialogs, before and after placement", () => {
    const { button, note } = setup();
    expect(LAYER.tooltip).toBeGreaterThan(LAYER.modal);
    expect(note().parentElement).toBe(document.body);
    expect(note().style.zIndex).toBe(String(LAYER.tooltip));
    fireEvent.mouseEnter(button);
    expect(note().style.zIndex).toBe(String(LAYER.tooltip));
  });

  it("opens on hover and closes shortly after the pointer leaves", () => {
    vi.useFakeTimers();
    const { button, note } = setup();
    fireEvent.mouseEnter(button);
    expect(note()).toBeVisible();
    fireEvent.mouseLeave(button);
    fireEvent.mouseEnter(note());
    act(() => {
      vi.advanceTimersByTime(500);
    });
    expect(note()).toBeVisible();
    fireEvent.mouseLeave(note());
    act(() => {
      vi.advanceTimersByTime(500);
    });
    expect(button).toHaveAttribute("aria-expanded", "false");
  });

  it("opens on keyboard focus and closes on blur", () => {
    const { button, note } = setup();
    fireEvent.focus(button);
    expect(note()).toBeVisible();
    fireEvent.blur(button);
    expect(note()).not.toBeVisible();
  });

  it("toggles on click and closes on Escape or an outside press, not a press inside the note", () => {
    const { button, note } = setup();
    fireEvent.click(button);
    expect(button).toHaveAttribute("aria-expanded", "true");
    fireEvent.click(button);
    expect(button).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(button);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(button).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(button);
    fireEvent.mouseDown(note());
    expect(button).toHaveAttribute("aria-expanded", "true");
    fireEvent.mouseDown(screen.getByRole("button", { name: "elsewhere" }));
    expect(button).toHaveAttribute("aria-expanded", "false");
  });

  it("stays pinned while text inside the note is pressed or selected", () => {
    const { button, note } = setup();
    act(() => {
      button.focus();
    });
    fireEvent.click(button);
    // A press on the note's text moves focus off the button, to nothing focusable.
    fireEvent.mouseDown(note());
    fireEvent.blur(button, { relatedTarget: null });
    expect(button).toHaveAttribute("aria-expanded", "true");
    expect(note()).toBeVisible();
    fireEvent.mouseDown(screen.getByRole("button", { name: "elsewhere" }));
    expect(button).toHaveAttribute("aria-expanded", "false");
  });

  it("unpins on a later blur after a press inside a note that was only hovered open", () => {
    vi.useFakeTimers();
    const { button, note } = setup();
    fireEvent.mouseEnter(button);
    fireEvent.mouseDown(note());
    act(() => {
      button.focus();
    });
    fireEvent.click(button);
    fireEvent.blur(button, { relatedTarget: screen.getByRole("button", { name: "elsewhere" }) });
    fireEvent.mouseLeave(button);
    expect(button).toHaveAttribute("aria-expanded", "true");
    act(() => {
      vi.advanceTimersByTime(500);
    });
    expect(button).toHaveAttribute("aria-expanded", "false");
  });

  it("does not keep the pin for a press that cannot blur the button, such as a right click", () => {
    const { button, note } = setup();
    act(() => {
      button.focus();
    });
    fireEvent.click(button);
    fireEvent.mouseDown(note(), { button: 2 });
    fireEvent.blur(button, { relatedTarget: screen.getByRole("button", { name: "elsewhere" }) });
    expect(button).toHaveAttribute("aria-expanded", "false");
  });

  it("forgets a press inside the note once it has passed, even with no blur", () => {
    vi.useFakeTimers();
    const { button, note } = setup();
    act(() => {
      button.focus();
    });
    fireEvent.click(button);
    fireEvent.mouseDown(note());
    act(() => {
      vi.advanceTimersByTime(1);
    });
    fireEvent.blur(button, { relatedTarget: screen.getByRole("button", { name: "elsewhere" }) });
    expect(button).toHaveAttribute("aria-expanded", "false");
  });

  it("forgets a press inside the note when the note closes", () => {
    vi.useFakeTimers();
    const { button, note } = setup();
    act(() => {
      button.focus();
    });
    fireEvent.click(button);
    fireEvent.mouseDown(note());
    fireEvent.keyDown(document, { key: "Escape" });
    expect(button).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(button);
    fireEvent.blur(button, { relatedTarget: screen.getByRole("button", { name: "elsewhere" }) });
    expect(button).toHaveAttribute("aria-expanded", "false");
  });

  it("stays pinned while focus moves into the note, and unpins when it moves elsewhere", () => {
    render(
      <div>
        <InfoTip label="About link">
          See <a href="#docs">the docs</a>.
        </InfoTip>
        <button type="button">elsewhere</button>
      </div>,
    );
    const button = screen.getByRole("button", { name: "About link" });
    fireEvent.focus(button);
    fireEvent.click(button);
    fireEvent.blur(button, { relatedTarget: screen.getByText("the docs") });
    expect(button).toHaveAttribute("aria-expanded", "true");
    fireEvent.focus(button);
    fireEvent.blur(button, { relatedTarget: screen.getByRole("button", { name: "elsewhere" }) });
    expect(button).toHaveAttribute("aria-expanded", "false");
  });

  it("places the note inside the viewport", () => {
    const viewport = { width: 400, height: 300 };
    const note = { width: 200, height: 100 };
    const rect = (left: number, top: number) => ({ left, top, right: left + 14, bottom: top + 14, width: 14, height: 14 }) as DOMRect;
    expect(placeNote(rect(100, 20), note, viewport)).toEqual({ top: 40, left: 8 });
    expect(placeNote(rect(390, 20), note, viewport)).toEqual({ top: 40, left: 192 });
    expect(placeNote(rect(150, 250), note, viewport)).toEqual({ top: 144, left: 57 });
  });
});
