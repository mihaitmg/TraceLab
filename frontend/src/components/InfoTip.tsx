/**
 * A small circled-i button that explains the control next to it. The note opens on
 * hover or keyboard focus, and a click pins it open (or closes it) for touch and
 * keyboard users; Escape or a press outside closes it. The note is portalled to the
 * document body and placed with fixed coordinates clamped to the viewport, so a
 * scrolling panel or an `overflow: hidden` ancestor never clips it, and it sits on the
 * tooltip layer, above any modal dialog it is opened from.
 */
import { Info } from "lucide-react";
import { type ReactNode, useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { cn } from "../lib/cn";
import { LAYER } from "./layers";
import { type NotePosition, placeNote } from "./placeNote";
import { useEscapeKey } from "./useDismiss";

const HOVER_CLOSE_MS = 120;

export function InfoTip({ label, children, className }: { label: string; children: ReactNode; className?: string }) {
  const id = useId();
  const buttonRef = useRef<HTMLButtonElement>(null);
  const noteRef = useRef<HTMLDivElement>(null);
  const rootRef = useRef<HTMLSpanElement>(null);
  const closeTimer = useRef<number | null>(null);
  // A press inside the note blurs the button to nothing focusable: that blur keeps the pin.
  // The flag lasts until the press has been handled (the next macrotask) or the note closes.
  const pressedNote = useRef(false);
  const pressTimer = useRef<number | null>(null);
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const [pinned, setPinned] = useState(false);
  const [position, setPosition] = useState<NotePosition | null>(null);
  const open = hovered || focused || pinned;

  const cancelClose = () => {
    if (closeTimer.current !== null) window.clearTimeout(closeTimer.current);
    closeTimer.current = null;
  };
  const hoverOn = () => {
    cancelClose();
    setHovered(true);
  };
  const hoverOff = () => {
    cancelClose();
    closeTimer.current = window.setTimeout(() => {
      setHovered(false);
    }, HOVER_CLOSE_MS);
  };
  const forgetPress = () => {
    if (pressTimer.current !== null) window.clearTimeout(pressTimer.current);
    pressTimer.current = null;
    pressedNote.current = false;
  };
  const close = useCallback(() => {
    if (closeTimer.current !== null) window.clearTimeout(closeTimer.current);
    closeTimer.current = null;
    forgetPress();
    setHovered(false);
    setFocused(false);
    setPinned(false);
  }, []);

  useEscapeKey(open, close);
  useEffect(() => {
    if (!open) return;
    // The note lives in a portal: a press inside it is not outside.
    const onPointer = (event: MouseEvent) => {
      const target = event.target as Node;
      if (!rootRef.current?.contains(target) && !noteRef.current?.contains(target)) close();
    };
    document.addEventListener("mousedown", onPointer);
    return () => {
      document.removeEventListener("mousedown", onPointer);
    };
  }, [open, close]);

  useLayoutEffect(() => {
    if (!open) return;
    const place = () => {
      const anchor = buttonRef.current?.getBoundingClientRect();
      const note = noteRef.current;
      if (!anchor || !note) return;
      setPosition(placeNote(anchor, { width: note.offsetWidth, height: note.offsetHeight }, { width: window.innerWidth, height: window.innerHeight }));
    };
    place();
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [open]);

  useEffect(
    () => () => {
      cancelClose();
      forgetPress();
    },
    [],
  );

  const noteId = `${id}-note`;
  return (
    <span ref={rootRef} className={cn("inline-flex", className)}>
      <button
        ref={buttonRef}
        type="button"
        aria-label={label}
        aria-expanded={open}
        aria-describedby={noteId}
        onMouseEnter={hoverOn}
        onMouseLeave={hoverOff}
        onFocus={() => {
          setFocused(true);
        }}
        onBlur={(event) => {
          setFocused(false);
          const intoNote = event.relatedTarget instanceof Node && noteRef.current?.contains(event.relatedTarget);
          if (!intoNote && !pressedNote.current) setPinned(false);
          pressedNote.current = false;
        }}
        onClick={() => {
          if (pinned) close();
          else setPinned(true);
        }}
        className={cn("inline-flex cursor-help items-center rounded-full text-slate-500 transition-colors hover:text-sky-300", open && "text-sky-300")}
      >
        <Info className="size-3.5" aria-hidden />
      </button>
      {createPortal(
        <div
          ref={noteRef}
          id={noteId}
          role="tooltip"
          hidden={!open}
          onMouseEnter={hoverOn}
          onMouseLeave={hoverOff}
          onMouseDown={(event) => {
            // Only a primary press moves focus, and only off a focused button; the blur it
            // causes runs before the next macrotask, which forgets the press either way.
            if (event.button !== 0 || document.activeElement !== buttonRef.current) return;
            forgetPress();
            pressedNote.current = true;
            pressTimer.current = window.setTimeout(forgetPress, 0);
          }}
          style={position ? { zIndex: LAYER.tooltip, top: position.top, left: position.left } : { zIndex: LAYER.tooltip, top: 0, left: 0, visibility: "hidden" }}
          className="fixed w-72 max-w-[calc(100vw-16px)] rounded-lg border border-line-strong bg-panel-raised p-3 text-left font-sans text-xs font-normal normal-case leading-relaxed tracking-normal text-slate-300 shadow-xl shadow-black/40"
        >
          {children}
        </div>,
        document.body,
      )}
    </span>
  );
}
