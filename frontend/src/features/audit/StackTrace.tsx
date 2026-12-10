/**
 * A Valgrind stack trace, innermost frame first. User frames are buttons that reveal
 * their line in the editor; shared by a diagnostic's primary stack and its aux stacks.
 */
import type { ValgrindFrame } from "../../api/contracts";
import { editorStore } from "../../session/editorStore";
import { isUserFrame } from "./auditModel";

interface StackTraceProps {
  frames: readonly ValgrindFrame[];
  tone: "error" | "warning";
  label: string;
}

export function StackTrace({ frames, tone, label }: StackTraceProps) {
  if (frames.length === 0) return null;
  return (
    <ol aria-label={label} className="mt-2 space-y-0.5 rounded-md border border-line bg-canvas p-1.5 font-mono text-[11px]">
      {frames.map((frame, i) => {
        const where = frame.file ? `${frame.file}${frame.line > 0 ? `:${String(frame.line)}` : ""}` : frame.ip;
        return (
          <li key={`${frame.ip}:${String(i)}`}>
            {isUserFrame(frame) ? (
              <button
                type="button"
                onClick={() => {
                  editorStore.getState().revealLine(frame.line, tone);
                }}
                className="flex w-full cursor-pointer items-center gap-2 rounded px-1.5 py-0.5 text-left text-sky-200 transition-colors hover:bg-sky-900/40"
                title={`Show line ${String(frame.line)} in the editor`}
              >
                <span className="w-6 shrink-0 text-slate-500">#{i}</span>
                <span className="font-bold text-emerald-300">{frame.fn}</span>
                <span className="ml-auto truncate underline decoration-dotted underline-offset-2">{where}</span>
              </button>
            ) : (
              <div className="flex items-center gap-2 px-1.5 py-0.5 text-slate-500">
                <span className="w-6 shrink-0">#{i}</span>
                <span>{frame.fn}</span>
                <span className="ml-auto truncate">{where}</span>
              </div>
            )}
          </li>
        );
      })}
    </ol>
  );
}
