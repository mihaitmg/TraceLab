import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { onRovingKeyDown } from "./rovingFocus";

function Group({ disabled = [] as string[] }) {
  const [value, setValue] = useState("b");
  return (
    <div role="radiogroup" aria-label="Letters" onKeyDown={onRovingKeyDown}>
      {["a", "b", "c", "d"].map((item) => (
        <button
          key={item}
          type="button"
          role="radio"
          aria-checked={value === item}
          tabIndex={value === item ? 0 : -1}
          disabled={disabled.includes(item)}
          onClick={() => {
            setValue(item);
          }}
        >
          {item}
        </button>
      ))}
    </div>
  );
}

const radio = (name: string) => screen.getByRole("radio", { name });

describe("onRovingKeyDown", () => {
  it("moves focus and the choice with the arrow keys, wrapping at the ends", () => {
    render(<Group />);
    radio("b").focus();
    fireEvent.keyDown(radio("b"), { key: "ArrowRight" });
    expect(radio("c")).toHaveFocus();
    expect(radio("c")).toBeChecked();
    fireEvent.keyDown(radio("c"), { key: "ArrowDown" });
    fireEvent.keyDown(radio("d"), { key: "ArrowRight" });
    expect(radio("a")).toHaveFocus();
    expect(radio("a")).toBeChecked();
    fireEvent.keyDown(radio("a"), { key: "ArrowLeft" });
    expect(radio("d")).toBeChecked();
    fireEvent.keyDown(radio("d"), { key: "ArrowUp" });
    expect(radio("c")).toBeChecked();
    fireEvent.keyDown(radio("c"), { key: "Home" });
    expect(radio("a")).toHaveFocus();
    fireEvent.keyDown(radio("a"), { key: "End" });
    expect(radio("d")).toHaveFocus();
    expect(radio("d")).toBeChecked();
  });

  it("skips disabled items", () => {
    render(<Group disabled={["c", "a"]} />);
    radio("b").focus();
    fireEvent.keyDown(radio("b"), { key: "ArrowRight" });
    expect(radio("d")).toBeChecked();
    fireEvent.keyDown(radio("d"), { key: "ArrowRight" });
    expect(radio("b")).toBeChecked();
    fireEvent.keyDown(radio("b"), { key: "Home" });
    expect(radio("b")).toHaveFocus();
  });

  it("leaves other keys alone", () => {
    render(<Group />);
    radio("b").focus();
    const event = fireEvent.keyDown(radio("b"), { key: "Enter" });
    expect(event).toBe(true);
    expect(radio("b")).toBeChecked();
  });
});
