/** Close a popup on a pointer press outside `rootRef` or on Escape, while it is open. */
import { type RefObject, useEffect, useRef } from "react";

export function useDismiss(rootRef: RefObject<HTMLElement | null>, open: boolean, onDismiss: (reason: "outside" | "escape") => void): void {
  const dismissRef = useRef(onDismiss);
  useEffect(() => {
    dismissRef.current = onDismiss;
  }, [onDismiss]);

  useEffect(() => {
    if (!open) return;
    const onPointer = (event: PointerEvent | MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) dismissRef.current("outside");
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") dismissRef.current("escape");
    };
    document.addEventListener("mousedown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [open, rootRef]);
}
