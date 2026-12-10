/** Tailwind classes of the audit view's tones (cards, chips and their text). */
import type { Tone } from "./auditModel";

export const TONE_CARD: Readonly<Record<Tone, string>> = {
  rose: "border-rose-500/60 bg-rose-950/40 text-rose-200",
  orange: "border-orange-500/60 bg-orange-950/40 text-orange-200",
  amber: "border-amber-500/60 bg-amber-950/40 text-amber-200",
  sky: "border-sky-500/60 bg-sky-950/40 text-sky-200",
  emerald: "border-emerald-500/50 bg-emerald-950/30 text-emerald-200",
  slate: "border-line bg-panel text-slate-300",
};

export const TONE_TEXT: Readonly<Record<Tone, string>> = {
  rose: "text-rose-300",
  orange: "text-orange-300",
  amber: "text-amber-300",
  sky: "text-sky-300",
  emerald: "text-emerald-300",
  slate: "text-slate-300",
};
