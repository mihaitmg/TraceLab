import { useCallback, useEffect, useRef } from "react";

/** Every way a drag can end: released, cancelled by the browser, or capture lost. */
const END_EVENTS = ["pointerup", "pointercancel", "lostpointercapture"] as const;

/** Vertical drag handle that reports the pointer position as a fraction of its parent. */
export function Splitter({ onResize, label }: { onResize: (fraction: number) => void; label: string }) {
  const ref = useRef<HTMLDivElement | null>(null);
  const endDrag = useRef<(() => void) | null>(null);

  useEffect(
    () => () => {
      endDrag.current?.();
    },
    [],
  );

  const onPointerDown = useCallback(
    (event: React.PointerEvent<HTMLDivElement>) => {
      const handle = ref.current;
      const parent = handle?.parentElement;
      if (!handle || !parent) return;
      endDrag.current?.();
      const rect = parent.getBoundingClientRect();
      if (rect.width <= 0) return;
      const move = (e: PointerEvent) => { onResize((e.clientX - rect.left) / rect.width); };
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
    [onResize],
  );

  return (
    <div
      ref={ref}
      role="separator"
      aria-orientation="vertical"
      aria-label={label}
      onPointerDown={onPointerDown}
      className="group relative w-1 shrink-0 cursor-col-resize bg-line transition-colors hover:bg-sky-500/60"
    >
      <div className="absolute inset-y-0 -left-1.5 -right-1.5" />
    </div>
  );
}
