import { classifyValue, shortAddress, truncate } from "../lib/format";
import { cn } from "../lib/cn";

/**
 * One C value, coloured by kind: `⏚ NULL`, `→ 0x…5010`, `∞`, numbers, chars, strings.
 * `tone` replaces the kind colour (a hazard: a dangling pointer, a value read from freed
 * memory), so the two colour utilities never compete.
 */
export function ValueText({ value, max = 28, className, tone }: { value: unknown; max?: number; className?: string; tone?: string | undefined }) {
  const kind = classifyValue(value);
  const text = String(value);
  switch (kind) {
    case "null":
      return <span className={cn("font-semibold", tone ?? "text-slate-500", className)}>⏚ NULL</span>;
    case "pointer":
      return (
        <span className={cn("font-semibold", tone ?? "text-amber-300", className)} title={text}>
          → {shortAddress(text)}
        </span>
      );
    case "infinity":
      return <span className={cn("font-bold", tone ?? "text-violet-300", className)}>{text}</span>;
    case "number":
      return <span className={cn("font-semibold", tone ?? "text-emerald-300", className)}>{text}</span>;
    case "char":
    case "string":
      return <span className={cn(tone ?? "text-lime-300", className)} title={text}>{truncate(text, max)}</span>;
    case "summary":
      return <span className={cn(tone ?? "text-sky-300", className)} title={text}>{truncate(text, max)}</span>;
    case "text":
      return <span className={cn(tone ?? "text-slate-200", className)} title={text}>{truncate(text, max)}</span>;
  }
}
