/**
 * Compact live banner over the bottom of the editor: the use-after-free and out-of-bounds
 * accesses the line just executed performed, and the blocks it leaked, shown only on that
 * step. Clicking one jumps to its line. The Memory audit tab (Valgrind) remains the full, whole-program report.
 */
import { AlertTriangle, ShieldAlert } from "lucide-react";
import { cn } from "../../lib/cn";
import { editorStore } from "../../session/editorStore";
import { selectCurrentFrame, useTrace } from "../../session/traceStore";
import type { RevealTone } from "../../session/editorStore";
import { memoryWarnings, type SafetyTone, warningDetail, warningSentence, warningTitle, warningTone } from "./memorySafety";

/** More than this many accesses in one step collapse into a "+N more" line. */
const MAX_SHOWN = 3;

const TONES: Record<SafetyTone, { frame: string; title: string; icon: string }> = {
  error: { frame: "border-rose-500/60 shadow-rose-950/60", title: "text-rose-300", icon: "text-rose-400" },
  warning: { frame: "border-amber-500/60 shadow-amber-950/60", title: "text-amber-300", icon: "text-amber-400" },
  leak: { frame: "border-orange-500/60 shadow-orange-950/60", title: "text-orange-300", icon: "text-orange-400" },
};

/** The editor flash of a jump: a leak flashes as a warning. */
const REVEAL: Readonly<Record<SafetyTone, RevealTone>> = { error: "error", leak: "warning", warning: "warning" };

/** The banner takes the most severe tone among the step's warnings. */
function bannerTone(tones: readonly SafetyTone[]): SafetyTone {
  if (tones.includes("error")) return "error";
  return tones.includes("leak") ? "leak" : "warning";
}

export function MemoryWarningBanner() {
  const frame = useTrace(selectCurrentFrame);
  const warnings = memoryWarnings(frame);
  if (!frame || warnings.length === 0) return null;
  const tone = bannerTone(warnings.map(warningTone));
  const hidden = warnings.length - MAX_SHOWN;

  return (
    <section
      role="status"
      aria-label="Memory safety warnings"
      className={cn("absolute inset-x-3 bottom-3 z-10 rounded-md border bg-slate-950/95 px-3 py-2 shadow-lg backdrop-blur-sm", TONES[tone].frame)}
    >
      <h2 className={cn("flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider", TONES[tone].title)}>
        <ShieldAlert className="size-3.5" />
        Memory safety · step {frame.step}
        <span className="ml-auto font-normal normal-case tracking-normal text-slate-500">Full report: Memory audit tab</span>
      </h2>
      <ul className="mt-1 flex flex-col gap-0.5">
        {warnings.slice(0, MAX_SHOWN).map((warning) => {
          const own = TONES[warningTone(warning)];
          return (
            <li key={`${warning.kind}:${warning.access ?? ""}:${warning.expression}:${warning.address ?? ""}`}>
              <button
                type="button"
                onClick={() => {
                  editorStore.getState().revealLine(warning.line, REVEAL[warningTone(warning)]);
                }}
                title={`${warningSentence(warning, frame.step)}. Click to show line ${String(warning.line)}.`}
                className="flex w-full cursor-pointer items-baseline gap-2 rounded px-1 py-0.5 text-left text-xs hover:bg-white/5"
              >
                <AlertTriangle className={cn("size-3 shrink-0 self-center", own.icon)} />
                <span className={cn("shrink-0 font-semibold", own.title)}>{warningTitle(warning)}</span>
                <code className="shrink-0 font-mono text-slate-100">{warning.expression}</code>
                <span className="min-w-0 truncate text-slate-400">{warningDetail(warning, frame.step)}</span>
                <span className="ml-auto shrink-0 font-mono text-[10px] text-slate-500">line {warning.line}</span>
              </button>
            </li>
          );
        })}
      </ul>
      {hidden > 0 && <p className="mt-0.5 px-1 text-[11px] text-slate-500">+{hidden} more on this step</p>}
    </section>
  );
}
