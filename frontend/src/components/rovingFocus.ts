/**
 * Arrow-key navigation for a radio group or tab list (WAI-ARIA roving focus): the
 * container's handler moves focus to the next enabled radio or tab and chooses it, so
 * the group is one tab stop. Each item sets `tabIndex={rovingTabIndex(selected)}`.
 */
import type { KeyboardEvent } from "react";

const ITEMS = '[role="radio"], [role="tab"]';
const STEPS: Readonly<Record<string, number>> = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 };

/** Only the selected item is in the tab order; arrows reach the others. */
export function rovingTabIndex(selected: boolean): 0 | -1 {
  return selected ? 0 : -1;
}

/** Container `onKeyDown`: arrows step with wrap-around, Home / End jump; disabled items are skipped. */
export function onRovingKeyDown(event: KeyboardEvent<HTMLElement>): void {
  const step = STEPS[event.key];
  if (step === undefined && event.key !== "Home" && event.key !== "End") return;
  const items = Array.from(event.currentTarget.querySelectorAll<HTMLElement>(ITEMS)).filter((item) => !(item as HTMLButtonElement).disabled);
  const current = items.findIndex((item) => item.contains(event.target as Node));
  if (current < 0) return;
  const next = event.key === "Home" ? 0 : event.key === "End" ? items.length - 1 : (current + (step ?? 0) + items.length) % items.length;
  event.preventDefault();
  const target = items[next];
  if (!target) return;
  target.focus();
  // Selection follows focus: the item's own click handler makes the choice.
  if (next !== current) target.click();
}
