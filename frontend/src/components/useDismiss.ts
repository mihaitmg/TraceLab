/** Close a popup on a pointer press outside `rootRef` or on Escape, while it is open. */
import { type RefObject, useEffect, useRef } from "react";

export function useDismiss(rootRef: RefObject<HTMLElement | null>, open: boolean, onDismiss: (reason: "outside" | "escape") => void): void {
  const dismissRef = useRef(onDismiss);
  useEffect(() => {
    dismissRef.current = onDismiss;
  }, [onDismiss]);

  useEscapeKey(open, () => {
    dismissRef.current("escape");
  });

  useEffect(() => {
    if (!open) return;
    const onPointer = (event: PointerEvent | MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) dismissRef.current("outside");
    };
    document.addEventListener("mousedown", onPointer);
    return () => {
      document.removeEventListener("mousedown", onPointer);
    };
  }, [open, rootRef]);
}

/**
 * Every open layer that closes on Escape, most recently opened last. One Escape closes
 * only the top one, so a note opened inside a dialog (or over the bit inspector) goes
 * first and the layer under it stays until the next Escape.
 */
const escapeLayers: { readonly current: () => void }[] = [];

function onEscapeKey(event: KeyboardEvent): void {
  if (event.key === "Escape") escapeLayers.at(-1)?.current();
}

/**
 * Call `onEscape` on Escape anywhere in the document, while `open` and no layer opened
 * after it is still open. The Escape half of `useDismiss`, for inline panels that must
 * survive presses elsewhere (stepping by mouse).
 */
export function useEscapeKey(open: boolean, onEscape: () => void): void {
  const escapeRef = useRef(onEscape);
  useEffect(() => {
    escapeRef.current = onEscape;
  }, [onEscape]);

  useEffect(() => {
    if (!open) return;
    if (escapeLayers.length === 0) document.addEventListener("keydown", onEscapeKey);
    escapeLayers.push(escapeRef);
    return () => {
      const index = escapeLayers.indexOf(escapeRef);
      if (index >= 0) escapeLayers.splice(index, 1);
      if (escapeLayers.length === 0) document.removeEventListener("keydown", onEscapeKey);
    };
  }, [open]);
}
