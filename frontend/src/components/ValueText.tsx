import { classifyValue, shortAddress, truncate } from "../lib/format";
import { cn } from "../lib/cn";

/** One C value, coloured by kind: `⏚ NULL`, `→ 0x…5010`, `∞`, numbers, chars, strings. */
export function ValueText({ value, max = 28, className }: { value: unknown; max?: number; className?: string }) {
  const kind = classifyValue(value);
  const text = String(value);
  switch (kind) {
    case "null":
      return <span className={cn("font-semibold text-slate-500", className)}>⏚ NULL</span>;
    case "pointer":
      return (
        <span className={cn("font-semibold text-amber-300", className)} title={text}>
          → {shortAddress(text)}
        </span>
      );
    case "infinity":
      return <span className={cn("font-bold text-violet-300", className)}>{text}</span>;
    case "number":
      return <span className={cn("font-semibold text-emerald-300", className)}>{text}</span>;
    case "char":
    case "string":
      return <span className={cn("text-lime-300", className)} title={text}>{truncate(text, max)}</span>;
    case "summary":
      return <span className={cn("text-sky-300", className)} title={text}>{truncate(text, max)}</span>;
    case "text":
      return <span className={cn("text-slate-200", className)} title={text}>{truncate(text, max)}</span>;
  }
}
