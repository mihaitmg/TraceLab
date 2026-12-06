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
 * Call `onEscape` on Escape anywhere in the document, while `open`. The Escape half of
 * `useDismiss`, for inline panels that must survive presses elsewhere (stepping by mouse).
 */
export function useEscapeKey(open: boolean, onEscape: () => void): void {
  const escapeRef = useRef(onEscape);
  useEffect(() => {
    escapeRef.current = onEscape;
  }, [onEscape]);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") escapeRef.current();
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);
}
