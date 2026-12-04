import { useCallback, useRef } from "react";

/** Vertical drag handle that reports the pointer position as a fraction of its parent. */
export function Splitter({ onResize, label }: { onResize: (fraction: number) => void; label: string }) {
  const ref = useRef<HTMLDivElement | null>(null);

  const onPointerDown = useCallback(
    (event: React.PointerEvent<HTMLDivElement>) => {
      const handle = ref.current;
      const parent = handle?.parentElement;
      if (!handle || !parent) return;
      handle.setPointerCapture(event.pointerId);
      const rect = parent.getBoundingClientRect();
      const move = (e: PointerEvent) => { onResize((e.clientX - rect.left) / rect.width); };
      const up = () => {
        handle.removeEventListener("pointermove", move);
        handle.removeEventListener("pointerup", up);
        document.body.style.cursor = "";
      };
      document.body.style.cursor = "col-resize";
      handle.addEventListener("pointermove", move);
      handle.addEventListener("pointerup", up);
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
