/**
 * Keyboard focus for a modal dialog: it moves into the dialog when it opens, Tab and
 * Shift+Tab cycle through the dialog's controls only, and it goes back to the element
 * that had it (the button that opened the dialog) when the dialog closes.
 */
import { type RefObject, useEffect } from "react";

const FOCUSABLE = "a[href], button, input, select, textarea, [tabindex]:not([tabindex='-1'])";

/** The dialog's controls that Tab can reach, in document order. */
function tabbable(root: HTMLElement): HTMLElement[] {
  return [...root.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((el) => !el.matches(":disabled") && !el.closest("fieldset[disabled], [hidden], [inert]"));
}

export function useModalFocus(dialogRef: RefObject<HTMLElement | null>): void {
  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    const opener = document.activeElement;
    (tabbable(dialog)[0] ?? dialog).focus();

    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Tab") return;
      const stops = tabbable(dialog);
      const first = stops[0];
      const last = stops.at(-1);
      if (!first || !last) {
        event.preventDefault();
        return;
      }
      const active = document.activeElement;
      // Focus outside the dialog (a removed button left it on <body>) re-enters at an edge.
      const inside = active instanceof Node && dialog.contains(active);
      if (event.shiftKey && (!inside || active === first)) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && (!inside || active === last)) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus();
    };
  }, [dialogRef]);
}
