import type { ButtonHTMLAttributes, ReactNode } from "react";
import { cn } from "../lib/cn";

type Tone = "neutral" | "primary" | "danger" | "success" | "warning";

const TONES: Record<Tone, string> = {
  neutral: "bg-slate-800/80 text-slate-200 hover:bg-slate-700 border-slate-700/80",
  // White text stays at WCAG AA contrast on the fill, hovered too.
  primary: "bg-sky-700 text-white hover:bg-sky-800 border-sky-500",
  danger: "bg-rose-600 text-white hover:bg-rose-500 border-rose-500",
  success: "bg-emerald-600 text-white hover:bg-emerald-500 border-emerald-500",
  warning: "bg-amber-500 text-slate-950 hover:bg-amber-400 border-amber-400",
};

export interface IconButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  icon: ReactNode;
  label: string;
  shortcut?: string;
  tone?: Tone;
  showLabel?: boolean;
}

export function IconButton({ icon, label, shortcut, tone = "neutral", showLabel = false, className, ...rest }: IconButtonProps) {
  const title = shortcut ? `${label} (${shortcut})` : label;
  return (
    <button
      type="button"
      title={title}
      aria-label={title}
      className={cn(
        "inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-md border px-2 text-xs font-semibold transition-colors",
        "disabled:pointer-events-none disabled:opacity-40",
        TONES[tone],
        className,
      )}
      {...rest}
    >
      {icon}
      {showLabel && <span>{label}</span>}
      {showLabel && shortcut && <kbd className="hidden font-mono text-[10px] font-normal opacity-90 xl:inline">{shortcut}</kbd>}
    </button>
  );
}
