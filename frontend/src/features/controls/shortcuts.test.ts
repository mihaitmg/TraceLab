import { describe, expect, it } from "vitest";
import { EDITOR_KEYBINDINGS, matchShortcut, shortcutLabel } from "./shortcuts";

const key = (k: string, mods: Partial<Record<"shiftKey" | "ctrlKey" | "metaKey" | "altKey", boolean>> = {}) => ({
  key: k,
  shiftKey: false,
  ctrlKey: false,
  metaKey: false,
  altKey: false,
  ...mods,
});

describe("matchShortcut", () => {
  it("maps debugger keys", () => {
    expect(matchShortcut(key("F10"))).toBe("stepOver");
    expect(matchShortcut(key("F11"))).toBe("stepInto");
    expect(matchShortcut(key("F11", { shiftKey: true }))).toBe("stepOut");
    expect(matchShortcut(key("F10", { shiftKey: true }))).toBe("stepBack");
    expect(matchShortcut(key("F8"))).toBe("togglePlay");
  });

  it("maps breakpoint navigation keys", () => {
    expect(matchShortcut(key("F5"))).toBe("continue");
    expect(matchShortcut(key("F5", { shiftKey: true }))).toBe("reverseContinue");
    expect(matchShortcut(key("F10", { ctrlKey: true }))).toBe("runToCursor");
    expect(matchShortcut(key("F10", { metaKey: true }))).toBe("runToCursor");
  });

  it("keeps F9 to the editor, where the caret names the line", () => {
    expect(matchShortcut(key("F9"))).toBeNull();
    expect(EDITOR_KEYBINDINGS.some((b) => b.action === "toggleBreakpoint" && b.key === "F9")).toBe(true);
    expect(EDITOR_KEYBINDINGS.some((b) => b.action === "continue" && b.key === "F5")).toBe(true);
    expect(shortcutLabel("toggleBreakpoint")).toBe("F9");
    expect(shortcutLabel("runToCursor")).toBe("Ctrl+F10");
  });

  it("runs on Ctrl+Enter or Cmd+Enter only", () => {
    expect(matchShortcut(key("Enter", { ctrlKey: true }))).toBe("run");
    expect(matchShortcut(key("Enter", { metaKey: true }))).toBe("run");
    expect(matchShortcut(key("Enter"))).toBeNull();
  });

  it("ignores Alt chords and unbound keys", () => {
    expect(matchShortcut(key("F10", { altKey: true }))).toBeNull();
    expect(matchShortcut(key("a"))).toBeNull();
  });

  it("exposes labels for tooltips", () => {
    expect(shortcutLabel("stepOver")).toBe("F10");
  });
});
