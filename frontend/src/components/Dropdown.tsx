/**
 * Dark-themed single-select listbox, replacing native `<select>` menus (which
 * browsers draw with the OS palette, light on most desktops).
 *
 * Keyboard: on the trigger, ArrowDown / ArrowUp / Enter / Space open the list; in the
 * list, ArrowUp / ArrowDown / Home / End move, Enter / Space choose, Escape closes and
 * returns focus to the trigger, Tab closes. A press outside closes it too.
 */
import { Check, ChevronDown } from "lucide-react";
import { type KeyboardEvent, type ReactNode, useEffect, useId, useRef, useState } from "react";
import { cn } from "../lib/cn";
import { type DropdownOption, groupOptions } from "./dropdownOptions";
import { useDismiss } from "./useDismiss";

export interface DropdownProps<T extends string> {
  value: T | null;
  options: readonly DropdownOption<T>[];
  onChange: (value: T) => void;
  /** Accessible name of the control. */
  label: string;
  /** Trigger text while no option is selected. */
  placeholder?: string;
  disabled?: boolean;
  /** Leading icon inside the trigger. */
  icon?: ReactNode;
  /** Visible caption before the value (`Trace`). */
  caption?: string;
  title?: string;
  className?: string;
  /** Classes for the trigger's value text (font, width). */
  valueClassName?: string;
  menuClassName?: string;
  align?: "left" | "right";
}

export function Dropdown<T extends string>({
  value,
  options,
  onChange,
  label,
  placeholder = "Select…",
  disabled = false,
  icon,
  caption,
  title,
  className,
  valueClassName,
  menuClassName,
  align = "left",
}: DropdownProps<T>) {
  const id = useId();
  const listId = `${id}-list`;
  const rootRef = useRef<HTMLDivElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const listRef = useRef<HTMLDivElement | null>(null);
  const [expanded, setOpen] = useState(false);
  // A control disabled while open (a run started) closes, and stays closed once enabled again.
  if (disabled && expanded) setOpen(false);
  const open = expanded && !disabled;
  const [active, setActive] = useState(0);
  const selectedIndex = options.findIndex((o) => o.value === value);
  const selected = selectedIndex >= 0 ? options[selectedIndex] : undefined;
  const groups = groupOptions(options);
  // Option indices in the order they are listed: grouped, so not always `options` order.
  const listed = groups.flatMap((group) => group.options.map(({ index }) => index));

  const close = (refocus: boolean) => {
    setOpen(false);
    if (refocus) triggerRef.current?.focus();
  };
  useDismiss(rootRef, open, (reason) => {
    close(reason === "escape");
  });

  const show = (index: number) => {
    if (disabled || options.length === 0) return;
    setActive(Math.min(options.length - 1, Math.max(0, index)));
    setOpen(true);
  };
  const choose = (index: number) => {
    const option = options[index];
    if (!option) return;
    close(true);
    if (option.value !== value) onChange(option.value);
  };

  useEffect(() => {
    if (!open) return;
    listRef.current?.focus();
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const node = document.getElementById(`${id}-opt-${String(active)}`);
    if (node && typeof node.scrollIntoView === "function") node.scrollIntoView({ block: "nearest" });
  }, [open, active, id]);

  const onTriggerKey = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp" || event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      show(selectedIndex >= 0 ? selectedIndex : event.key === "ArrowUp" ? (listed[listed.length - 1] ?? 0) : (listed[0] ?? 0));
    }
  };

  const onListKey = (event: KeyboardEvent<HTMLDivElement>) => {
    const step = (delta: number) => {
      setActive((i) => listed[Math.min(listed.length - 1, Math.max(0, listed.indexOf(i) + delta))] ?? i);
    };
    switch (event.key) {
      case "ArrowDown":
        event.preventDefault();
        step(1);
        return;
      case "ArrowUp":
        event.preventDefault();
        step(-1);
        return;
      case "Home":
        event.preventDefault();
        setActive(listed[0] ?? 0);
        return;
      case "End":
        event.preventDefault();
        setActive(listed[listed.length - 1] ?? 0);
        return;
      case "Enter":
      case " ":
        event.preventDefault();
        choose(active);
        return;
      case "Escape":
        event.preventDefault();
        event.stopPropagation();
        close(true);
        return;
      case "Tab":
        close(false);
        return;
    }
  };

  return (
    <div ref={rootRef} className={cn("relative", className)}>
      <button
        ref={triggerRef}
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? listId : undefined}
        aria-label={label}
        title={title}
        disabled={disabled}
        onClick={() => {
          if (open) close(false);
          else show(selectedIndex >= 0 ? selectedIndex : (listed[0] ?? 0));
        }}
        onKeyDown={onTriggerKey}
        className={cn(
          "flex h-8 w-full cursor-pointer items-center gap-2 rounded-md border border-line bg-panel px-2 text-xs text-slate-100 transition-colors",
          "hover:border-line-strong hover:bg-panel-raised disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:border-line disabled:hover:bg-panel",
          open && "border-sky-500/60",
        )}
      >
        {icon}
        {caption && <span className="hidden text-slate-400 sm:inline">{caption}</span>}
        <span className={cn("min-w-0 flex-1 truncate text-left", !selected && "text-slate-400", valueClassName)}>{selected?.label ?? placeholder}</span>
        <ChevronDown className={cn("size-3.5 shrink-0 text-slate-400 transition-transform duration-150", open && "rotate-180 text-sky-400")} />
      </button>
      {open && (
        <div
          ref={listRef}
          id={listId}
          role="listbox"
          tabIndex={-1}
          aria-label={label}
          aria-activedescendant={`${id}-opt-${String(active)}`}
          onKeyDown={onListKey}
          className={cn(
            "absolute top-full z-50 mt-1 max-h-80 min-w-full overflow-y-auto rounded-lg border border-line bg-panel py-1 text-slate-100 shadow-2xl outline-none",
            align === "right" ? "right-0" : "left-0",
            menuClassName,
          )}
        >
          {groups.map((group, groupIndex) => (
            // Keyed by position: a group name may hold spaces, which an id reference cannot.
            <div key={group.name ?? "-"} role={group.name ? "group" : "presentation"} aria-labelledby={group.name ? `${id}-group-${String(groupIndex)}` : undefined}>
              {group.name && (
                <div id={`${id}-group-${String(groupIndex)}`} role="presentation" className="px-3 pb-1 pt-2 font-mono text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  {group.name}
                </div>
              )}
              {group.options.map(({ option, index }) => {
                const isSelected = index === selectedIndex;
                return (
                  <div
                    key={option.value}
                    id={`${id}-opt-${String(index)}`}
                    role="option"
                    aria-selected={isSelected}
                    onMouseEnter={() => {
                      setActive(index);
                    }}
                    onMouseDown={(event) => {
                      event.preventDefault();
                    }}
                    onClick={() => {
                      choose(index);
                    }}
                    className={cn(
                      "flex cursor-pointer items-start gap-2 px-3 py-1.5 text-xs",
                      index === active ? "bg-sky-600/20 text-white" : "text-slate-200",
                      isSelected && "font-semibold text-sky-300",
                    )}
                  >
                    <Check className={cn("mt-0.5 size-3.5 shrink-0 text-sky-400", !isSelected && "invisible")} />
                    <span className="min-w-0">
                      <span className="block truncate">{option.label}</span>
                      {option.hint && <span className="block whitespace-normal text-[11px] font-normal leading-snug text-slate-400">{option.hint}</span>}
                    </span>
                  </div>
                );
              })}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
