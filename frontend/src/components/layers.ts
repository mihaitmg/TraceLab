/**
 * The z-index scale for layers portalled to the document body. They are siblings
 * there, so only their own z-index orders them; React appends a nested portal (a
 * tooltip inside a dialog) before its parent's, so an equal value would hide it.
 * In-flow stacking inside panels stays on Tailwind's `z-10`…`z-30`, below both.
 */
export const LAYER = {
  /** Full-screen modal dialogs and their backdrop. */
  modal: 50,
  /** Help notes and tooltips: above any modal, so a note opened inside one shows. */
  tooltip: 60,
} as const;
