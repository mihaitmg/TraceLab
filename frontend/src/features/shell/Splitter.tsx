import { useCallback, useEffect, useRef } from "react";

/** Every way a drag can end: released, cancelled by the browser, or capture lost. */
const END_EVENTS = ["pointerup", "pointercancel", "lostpointercapture"] as const;

/** Fraction of the parent one arrow key moves the handle. */
const KEY_STEP = 0.02;

export interface SplitterProps {
  /** Where the handle sits, as a fraction of its parent's width. */
  value: number;
  min: number;
  max: number;
  onResize: (fraction: number) => void;
  label: string;
}

/** Whole percent, so a key step never leaves floating-point dust in the reported value. */
const percent = (fraction: number) => Math.round(fraction * 100);

/**
 * Vertical drag handle that reports the pointer position as a fraction of its parent,
 * clamped to `[min, max]`. It is a focusable separator: the arrow keys move it, Home and
 * End jump to its bounds.
 */
export function Splitter({ value, min, max, onResize, label }: SplitterProps) {
  const ref = useRef<HTMLDivElement | null>(null);
  const endDrag = useRef<(() => void) | null>(null);
  const clamp = useCallback((fraction: number) => Math.min(max, Math.max(min, fraction)), [min, max]);

  useEffect(
    () => () => {
      endDrag.current?.();
    },
    [],
  );

  const onPointerDown = useCallback(
    (event: React.PointerEvent<HTMLDivElement>) => {
      // Only the primary button drags; a context menu or middle press must not.
      if (event.button !== 0) return;
      const handle = ref.current;
      const parent = handle?.parentElement;
      if (!handle || !parent) return;
      endDrag.current?.();
      const rect = parent.getBoundingClientRect();
      if (rect.width <= 0) return;
      // No text selection while dragging across the panes.
      event.preventDefault();
      const move = (e: PointerEvent) => {
        onResize(clamp((e.clientX - rect.left) / rect.width));
      };
      const end = () => {
        handle.removeEventListener("pointermove", move);
        for (const type of END_EVENTS) handle.removeEventListener(type, end);
        document.body.style.cursor = "";
        if (endDrag.current === end) endDrag.current = null;
      };
      endDrag.current = end;
      handle.setPointerCapture(event.pointerId);
      document.body.style.cursor = "col-resize";
      handle.addEventListener("pointermove", move);
      for (const type of END_EVENTS) handle.addEventListener(type, end);
    },
    [onResize, clamp],
  );

  const onKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    const target =
      event.key === "ArrowLeft"
        ? value - KEY_STEP
        : event.key === "ArrowRight"
          ? value + KEY_STEP
          : event.key === "Home"
            ? min
            : event.key === "End"
              ? max
              : null;
    if (target === null) return;
    event.preventDefault();
    onResize(clamp(percent(target) / 100));
  };

  return (
    <div
      ref={ref}
      role="separator"
      tabIndex={0}
      aria-orientation="vertical"
      aria-label={label}
      aria-valuenow={percent(value)}
      aria-valuemin={percent(min)}
      aria-valuemax={percent(max)}
      onPointerDown={onPointerDown}
      onKeyDown={onKeyDown}
      className="group relative w-1 shrink-0 cursor-col-resize bg-line transition-colors hover:bg-sky-500/60 focus-visible:bg-sky-500"
    >
      <div className="absolute inset-y-0 -left-1.5 -right-1.5" />
    </div>
  );
}
