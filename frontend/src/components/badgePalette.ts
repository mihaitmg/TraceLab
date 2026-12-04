import { hashName } from "../lib/format";

/** Literal class strings so Tailwind keeps them; one stable colour per variable name. */
const PALETTE = [
  "bg-sky-400 text-slate-950 border-sky-200 shadow-[0_0_10px_rgba(56,189,248,0.45)]",
  "bg-emerald-400 text-slate-950 border-emerald-200 shadow-[0_0_10px_rgba(52,211,153,0.45)]",
  "bg-fuchsia-500 text-white border-fuchsia-300 shadow-[0_0_10px_rgba(217,70,239,0.45)]",
  "bg-violet-500 text-white border-violet-300 shadow-[0_0_10px_rgba(139,92,246,0.45)]",
  "bg-cyan-300 text-slate-950 border-cyan-100 shadow-[0_0_10px_rgba(34,211,238,0.45)]",
  "bg-orange-400 text-slate-950 border-orange-200 shadow-[0_0_10px_rgba(251,146,60,0.45)]",
  "bg-lime-300 text-slate-950 border-lime-100 shadow-[0_0_10px_rgba(190,242,100,0.4)]",
  "bg-pink-400 text-slate-950 border-pink-200 shadow-[0_0_10px_rgba(244,114,182,0.45)]",
] as const;

export function badgeClass(name: string): string {
  return PALETTE[hashName(name) % PALETTE.length] ?? PALETTE[0];
}

/** Distinct colours for the cursors of one array, in a stable order. */
export function badgeClasses(names: readonly string[]): Map<string, string> {
  const used = new Set<number>();
  const result = new Map<string, string>();
  for (const name of [...names].sort()) {
    let slot = hashName(name) % PALETTE.length;
    for (let probe = 0; probe < PALETTE.length && used.has(slot); probe++) slot = (slot + 1) % PALETTE.length;
    used.add(slot);
    result.set(name, PALETTE[slot] ?? PALETTE[0]);
  }
  return result;
}
