/** One Memcheck diagnostic: kind, location chip, message, its stack and each aux note's stack. */
import type { ValgrindDiagnostic } from "../../api/contracts";
import { cn } from "../../lib/cn";
import { editorStore } from "../../session/editorStore";
import { type Tone, formatBytes, formatCount, isLeak, kindLabel, plural, userLocation } from "./auditModel";
import { StackTrace } from "./StackTrace";
import { TONE_CARD } from "./tones";

export function DiagnosticCard({ diagnostic, tone }: { diagnostic: ValgrindDiagnostic; tone: Tone }) {
  const leak = isLeak(diagnostic);
  const revealTone = leak ? "warning" : "error";
  const location = userLocation(diagnostic);
  return (
    <article aria-label={`${kindLabel(diagnostic.kind)} diagnostic`} className="rounded-lg border border-line bg-panel/90 p-3 shadow-md">
      <header className="mb-2 flex flex-wrap items-center gap-2">
        <span className={cn("rounded border px-1.5 py-0.5 font-mono text-[11px] font-bold", TONE_CARD[tone])}>{kindLabel(diagnostic.kind)}</span>
        {diagnostic.occurrences > 1 && <span className="font-mono text-[11px] text-slate-400">× {formatCount(diagnostic.occurrences)}</span>}
        {location && (
          <button
            type="button"
            onClick={() => {
              editorStore.getState().revealLine(location.line, revealTone);
            }}
            className="cursor-pointer rounded border border-sky-500/40 bg-sky-500/10 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-sky-300 transition-colors hover:bg-sky-500/25"
            title={`Show line ${String(location.line)} in the editor`}
          >
            {location.file}:{location.line}
            {location.fn && <span className="text-sky-400/70"> in {location.fn}()</span>}
          </button>
        )}
        {leak && diagnostic.bytes_leaked > 0 && (
          <span className="ml-auto rounded-full border border-line bg-canvas px-2 py-0.5 font-mono text-[11px] text-slate-300">
            {formatBytes(diagnostic.bytes_leaked)} in {plural(diagnostic.blocks_leaked, "block")}
          </span>
        )}
      </header>
      <p className="font-mono text-xs font-semibold text-slate-100">{diagnostic.what}</p>
      <StackTrace frames={diagnostic.stack} tone={revealTone} label="Stack trace" />
      {diagnostic.aux.map((aux, i) => (
        <div key={i} className="mt-2">
          <p className="border-l-2 border-amber-500/50 pl-2 font-mono text-[11px] text-amber-200/90">{aux.text}</p>
          <StackTrace frames={aux.stack} tone={revealTone} label={aux.text} />
        </div>
      ))}
    </article>
  );
}
