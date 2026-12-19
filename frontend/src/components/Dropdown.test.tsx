import { fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { Dropdown } from "./Dropdown";
import { type DropdownOption, groupOptions } from "./dropdownOptions";

type Fruit = "apple" | "pear" | "fig" | "kiwi";

const OPTIONS: readonly DropdownOption<Fruit>[] = [
  { value: "apple", label: "Apple", group: "Pome" },
  { value: "pear", label: "Pear", group: "Pome", hint: "Juicy" },
  { value: "fig", label: "Fig", group: "Other" },
  { value: "kiwi", label: "Kiwi", group: "Other" },
];

function Harness({
  initial = "pear",
  onChange,
  disabled = false,
  options = OPTIONS,
}: {
  initial?: Fruit | null;
  onChange?: (v: Fruit) => void;
  disabled?: boolean;
  options?: readonly DropdownOption<Fruit>[];
}) {
  const [value, setValue] = useState<Fruit | null>(initial);
  return (
    <div>
      <button type="button">outside</button>
      <Dropdown
        label="Fruit"
        placeholder="Pick one"
        value={value}
        options={options}
        disabled={disabled}
        onChange={(next) => {
          setValue(next);
          onChange?.(next);
        }}
      />
    </div>
  );
}

const trigger = () => screen.getByRole("button", { name: "Fruit" });

describe("Dropdown", () => {
  it("shows the selected label, or the placeholder", () => {
    const { unmount } = render(<Harness />);
    expect(trigger()).toHaveTextContent("Pear");
    expect(trigger()).toHaveAttribute("aria-expanded", "false");
    unmount();
    render(<Harness initial={null} />);
    expect(trigger()).toHaveTextContent("Pick one");
  });

  it("opens a grouped listbox and chooses with the mouse", () => {
    const onChange = vi.fn();
    render(<Harness onChange={onChange} />);
    fireEvent.click(trigger());
    const list = screen.getByRole("listbox", { name: "Fruit" });
    expect(within(list).getAllByRole("group").map((g) => g.textContent)).toEqual([expect.stringContaining("Pome"), expect.stringContaining("Other")]);
    expect(within(list).getByRole("option", { name: /Pear/ })).toHaveAttribute("aria-selected", "true");
    fireEvent.click(within(list).getByRole("option", { name: "Fig" }));
    expect(onChange).toHaveBeenCalledWith("fig");
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(trigger()).toHaveTextContent("Fig");
    expect(trigger()).toHaveFocus();
  });

  it("navigates with the keyboard from the current value", () => {
    const onChange = vi.fn();
    render(<Harness onChange={onChange} />);
    fireEvent.keyDown(trigger(), { key: "ArrowDown" });
    const list = screen.getByRole("listbox");
    expect(list).toHaveFocus();
    const activeLabel = () => document.getElementById(list.getAttribute("aria-activedescendant") ?? "")?.textContent;
    expect(activeLabel()).toContain("Pear");
    fireEvent.keyDown(list, { key: "ArrowDown" });
    fireEvent.keyDown(list, { key: "ArrowDown" });
    expect(activeLabel()).toBe("Kiwi");
    fireEvent.keyDown(list, { key: "ArrowDown" });
    expect(activeLabel()).toBe("Kiwi");
    fireEvent.keyDown(list, { key: "Home" });
    expect(activeLabel()).toBe("Apple");
    fireEvent.keyDown(list, { key: "End" });
    fireEvent.keyDown(list, { key: "ArrowUp" });
    fireEvent.keyDown(list, { key: "Enter" });
    expect(onChange).toHaveBeenCalledWith("fig");
  });

  it("labels each group by a heading id without whitespace, even when the group name has spaces", () => {
    render(
      <Harness
        options={[
          { value: "apple", label: "Apple", group: "Trees & graphs" },
          { value: "pear", label: "Pear", group: "Trees & graphs" },
          { value: "fig", label: "Fig", group: "Lists & memory" },
        ]}
      />,
    );
    fireEvent.click(trigger());
    const groups = within(screen.getByRole("listbox")).getAllByRole("group");
    expect(groups).toHaveLength(2);
    for (const group of groups) {
      const ref = group.getAttribute("aria-labelledby") ?? "";
      expect(ref).not.toMatch(/\s/);
      expect(document.getElementById(ref)).not.toBeNull();
    }
    expect(screen.getByRole("group", { name: "Trees & graphs" })).toBeInTheDocument();
    // Group headings at WCAG AA contrast: slate-500 on the panel was 3.9:1.
    expect(screen.getByText("Trees & graphs")).toHaveClass("text-slate-400");
    expect(screen.getByRole("group", { name: "Lists & memory" })).toBeInTheDocument();
  });

  it("moves through options in the order they are listed when groups are interleaved", () => {
    const onChange = vi.fn();
    render(
      <Harness
        initial="apple"
        onChange={onChange}
        options={[
          { value: "apple", label: "Apple", group: "Pome" },
          { value: "fig", label: "Fig", group: "Other" },
          { value: "pear", label: "Pear", group: "Pome" },
          { value: "kiwi", label: "Kiwi", group: "Other" },
        ]}
      />,
    );
    fireEvent.keyDown(trigger(), { key: "ArrowDown" });
    const list = screen.getByRole("listbox");
    const activeLabel = () => document.getElementById(list.getAttribute("aria-activedescendant") ?? "")?.textContent;
    // Listed as Pome (Apple, Pear), then Other (Fig, Kiwi).
    expect(activeLabel()).toBe("Apple");
    fireEvent.keyDown(list, { key: "ArrowDown" });
    expect(activeLabel()).toBe("Pear");
    fireEvent.keyDown(list, { key: "ArrowDown" });
    expect(activeLabel()).toBe("Fig");
    fireEvent.keyDown(list, { key: "End" });
    expect(activeLabel()).toBe("Kiwi");
    fireEvent.keyDown(list, { key: "ArrowUp" });
    expect(activeLabel()).toBe("Fig");
    fireEvent.keyDown(list, { key: "Home" });
    expect(activeLabel()).toBe("Apple");
    fireEvent.keyDown(list, { key: "ArrowDown" });
    fireEvent.keyDown(list, { key: "Enter" });
    expect(onChange).toHaveBeenCalledWith("pear");
  });

  it("opens an unselected dropdown on the first or last option as listed", () => {
    const options: readonly DropdownOption<Fruit>[] = [
      { value: "apple", label: "Apple", group: "Pome" },
      { value: "fig", label: "Fig", group: "Other" },
      { value: "pear", label: "Pear", group: "Pome" },
    ];
    render(<Harness initial={null} options={options} />);
    const activeLabel = () => {
      const list = screen.getByRole("listbox");
      return document.getElementById(list.getAttribute("aria-activedescendant") ?? "")?.textContent;
    };
    // Listed as Pome (Apple, Pear), then Other (Fig): Fig is last, though Pear ends the array.
    fireEvent.keyDown(trigger(), { key: "ArrowUp" });
    expect(activeLabel()).toBe("Fig");
    fireEvent.keyDown(screen.getByRole("listbox"), { key: "Escape" });
    fireEvent.keyDown(trigger(), { key: "ArrowDown" });
    expect(activeLabel()).toBe("Apple");
    fireEvent.keyDown(screen.getByRole("listbox"), { key: "Escape" });
    fireEvent.click(trigger());
    expect(activeLabel()).toBe("Apple");
  });

  it("closes on Escape and returns focus without choosing", () => {
    const onChange = vi.fn();
    render(<Harness onChange={onChange} />);
    fireEvent.keyDown(trigger(), { key: "Enter" });
    fireEvent.keyDown(screen.getByRole("listbox"), { key: "Escape" });
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(trigger()).toHaveFocus();
    expect(onChange).not.toHaveBeenCalled();
  });

  it("closes on a press outside", () => {
    render(<Harness />);
    fireEvent.click(trigger());
    expect(screen.getByRole("listbox")).toBeInTheDocument();
    fireEvent.mouseDown(screen.getByRole("button", { name: "outside" }));
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("does not choose the current value again", () => {
    const onChange = vi.fn();
    render(<Harness onChange={onChange} />);
    fireEvent.click(trigger());
    fireEvent.click(screen.getByRole("option", { name: /Pear/ }));
    expect(onChange).not.toHaveBeenCalled();
  });

  it("stays closed when it is enabled again after being disabled while open", () => {
    const view = render(<Harness />);
    fireEvent.click(trigger());
    expect(screen.getByRole("listbox")).toBeInTheDocument();
    view.rerender(<Harness disabled />);
    expect(screen.queryByRole("listbox")).toBeNull();
    view.rerender(<Harness />);
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("cannot be opened while disabled", () => {
    render(<Harness disabled />);
    expect(trigger()).toBeDisabled();
    fireEvent.keyDown(trigger(), { key: "ArrowDown" });
    expect(screen.queryByRole("listbox")).toBeNull();
  });
});

describe("groupOptions", () => {
  it("keeps the first-use order of groups and the original option indices", () => {
    const groups = groupOptions<Fruit>([
      { value: "fig", label: "Fig", group: "B" },
      { value: "apple", label: "Apple", group: "A" },
      { value: "kiwi", label: "Kiwi", group: "B" },
      { value: "pear", label: "Pear" },
    ]);
    expect(groups.map((g) => [g.name, g.options.map((o) => o.index)])).toEqual([
      ["B", [0, 2]],
      ["A", [1]],
      [null, [3]],
    ]);
  });
});
