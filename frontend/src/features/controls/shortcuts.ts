/** Debugger keyboard shortcuts, shared by the global listener and the Monaco editor. */
import { useEffect, useRef } from "react";

export type ShortcutAction =
  | "run"
  | "stepInto"
  | "stepOver"
  | "stepOut"
  | "stepBack"
  | "togglePlay"
  | "continue"
  | "reverseContinue"
  | "runToCursor"
  | "toggleBreakpoint";

interface KeyBinding {
  action: ShortcutAction;
  /** `KeyboardEvent.key`, also a valid Monaco `KeyCode` member name. */
  key: "F5" | "F8" | "F9" | "F10" | "F11" | "Enter";
  shift?: boolean;
  ctrlCmd?: boolean;
  /** Bound only inside the editor, where the caret says which line it applies to. */
  editorOnly?: boolean;
  label: string;
}

const KEYBINDINGS: readonly KeyBinding[] = [
  { action: "run", key: "Enter", ctrlCmd: true, label: "Ctrl+Enter" },
  { action: "stepOver", key: "F10", label: "F10" },
  { action: "stepInto", key: "F11", label: "F11" },
  { action: "stepOut", key: "F11", shift: true, label: "Shift+F11" },
  { action: "stepBack", key: "F10", shift: true, label: "Shift+F10" },
  { action: "togglePlay", key: "F8", label: "F8" },
  { action: "continue", key: "F5", label: "F5" },
  { action: "reverseContinue", key: "F5", shift: true, label: "Shift+F5" },
  { action: "runToCursor", key: "F10", ctrlCmd: true, label: "Ctrl+F10" },
  { action: "toggleBreakpoint", key: "F9", editorOnly: true, label: "F9" },
];

export const EDITOR_KEYBINDINGS = KEYBINDINGS;

export function shortcutLabel(action: ShortcutAction): string {
  return KEYBINDINGS.find((b) => b.action === action)?.label ?? "";
}

export function matchShortcut(event: Pick<KeyboardEvent, "key" | "shiftKey" | "ctrlKey" | "metaKey" | "altKey">): ShortcutAction | null {
  if (event.altKey) return null;
  const ctrlCmd = event.ctrlKey || event.metaKey;
  const hit = KEYBINDINGS.find(
    (b) => !b.editorOnly && b.key === event.key && Boolean(b.shift) === event.shiftKey && Boolean(b.ctrlCmd) === ctrlCmd,
  );
  return hit?.action ?? null;
}

/**
 * Window-level shortcuts; the Monaco editor handles its own while it has focus, and none
 * fires while a modal dialog is open.
 */
export function useGlobalShortcuts(onAction: (action: ShortcutAction) => void): void {
  const handlerRef = useRef(onAction);
  useEffect(() => {
    handlerRef.current = onAction;
  }, [onAction]);

  useEffect(() => {
    const listener = (event: KeyboardEvent) => {
      const target = event.target;
      if (target instanceof Element && target.closest(".monaco-editor")) return;
      // A modal dialog owns the keyboard: nothing may step or start a run behind it.
      if (document.querySelector('[aria-modal="true"]')) return;
      const action = matchShortcut(event);
      if (!action) return;
      // Every binding is a function key or Ctrl+Enter, so none of them types text and
      // they stay active in the stdin field and on the sliders (F5 never reloads the page).
      event.preventDefault();
      handlerRef.current(action);
    };
    window.addEventListener("keydown", listener);
    return () => {
      window.removeEventListener("keydown", listener);
    };
  }, []);
}
