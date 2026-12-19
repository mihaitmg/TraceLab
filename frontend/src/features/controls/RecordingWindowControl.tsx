/**
 * The *Window* button: record only part of the run. Its popover sets a start and a stop
 * bound (a line and which hit of it), each from typed numbers or the editor's caret line;
 * the backend runs natively up to the start and after the stop. Enter in a field applies.
 * An edited draft survives the popover closing (a click in the editor moves the caret)
 * until Apply, Clear, or the workspace replaces the window; an untouched one shows the
 * saved window, wherever the editor's edits have moved it. In the static demo the control
 * is disabled: the examples were recorded whole.
 */
import { Crosshair, Scissors } from "lucide-react";
import { useId, useRef, useState } from "react";
import type { RecordingWindow } from "../../api/contracts";
import { cn } from "../../lib/cn";
import { IS_DEMO_MODE } from "../../lib/demoMode";
import { useDismiss } from "../../components/useDismiss";
import { useEditorRequests } from "../../session/editorStore";
import { useWorkspace, workspaceStore } from "../../session/workspaceStore";
import { DEMO_WINDOW_HINT } from "../demo/demoCopy";
import { describeWindow, parseWindowFields, windowLabel } from "./windowModel";

interface Fields {
  startLine: string;
  startHit: string;
  stopLine: string;
  stopHit: string;
}

function fieldsOf(window: RecordingWindow | null): Fields {
  const start = window?.start ?? null;
  const stop = window?.stop ?? null;
  return {
    startLine: start ? String(start.line) : "",
    startHit: start ? String(start.hit ?? 1) : "",
    stopLine: stop ? String(stop.line) : "",
    stopHit: stop ? String(stop.hit ?? 1) : "",
  };
}

const INPUT =
  "w-16 rounded border border-line bg-canvas px-1.5 py-0.5 font-mono text-xs text-slate-100 disabled:opacity-50";

export function RecordingWindowControl({
  disabled = false,
}: {
  disabled?: boolean;
}) {
  const recordingWindow = useWorkspace((s) => s.window);
  const windowRevision = useWorkspace((s) => s.windowRevision);
  const lineCount = useWorkspace((s) => s.code.split("\n").length);
  const caret = useEditorRequests((s) => s.cursor);
  const [open, setOpen] = useState(false);
  // The user's edits and the window revision they were made over; a new revision drops them.
  const [draft, setDraft] = useState<{ fields: Fields; revision: number } | null>(null);
  const fields = draft?.revision === windowRevision ? draft.fields : fieldsOf(recordingWindow);
  const edit = (key: keyof Fields, value: string) => {
    setDraft({ fields: { ...fields, [key]: value }, revision: windowRevision });
  };
  const [problem, setProblem] = useState<string | null>(null);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const id = useId();
  const off = disabled || IS_DEMO_MODE;
  // Disabled while open (a run started): close, and stay closed once enabled again.
  if (off && open) setOpen(false);
  const shown = open && !off;
  useDismiss(rootRef, shown, () => {
    setOpen(false);
  });

  const openPopover = () => {
    setProblem(null);
    setOpen(true);
  };

  const apply = () => {
    const parsed = parseWindowFields(fields, lineCount);
    if (typeof parsed === "string") {
      setProblem(parsed);
      return;
    }
    workspaceStore.getState().setWindow(parsed);
    setDraft(null);
    setOpen(false);
  };

  const bound = (name: "start" | "stop", label: string) => {
    const lineKey = name === "start" ? "startLine" : "stopLine";
    const hitKey = name === "start" ? "startHit" : "stopHit";
    return (
      <fieldset className="flex items-center gap-2">
        <legend className="sr-only">{label}</legend>
        <label className="flex items-center gap-1.5 text-xs text-slate-300">
          <span className="w-16">{label}</span>
          <input
            id={`${id}-${name}-line`}
            className={INPUT}
            inputMode="numeric"
            aria-label={`${label} line`}
            placeholder="line"
            value={fields[lineKey]}
            onChange={(e) => {
              edit(lineKey, e.target.value);
            }}
          />
        </label>
        <label className="flex items-center gap-1 text-xs text-slate-400">
          hit
          <input
            className={INPUT}
            inputMode="numeric"
            aria-label={`${label} hit`}
            placeholder="1"
            value={fields[hitKey]}
            onChange={(e) => {
              edit(hitKey, e.target.value);
            }}
          />
        </label>
        <button
          type="button"
          className="inline-flex cursor-pointer items-center gap-1 rounded px-1.5 py-0.5 text-[11px] text-sky-300 hover:bg-sky-950/60 disabled:cursor-not-allowed disabled:opacity-40"
          title="Use the editor's caret line"
          aria-label={`Use caret line for ${label.toLowerCase()}`}
          disabled={caret === null}
          onClick={() => {
            if (caret) edit(lineKey, String(caret.line));
          }}
        >
          <Crosshair className="size-3" />
          caret
        </button>
      </fieldset>
    );
  };

  const button = (
    <button
      type="button"
      aria-haspopup="dialog"
      aria-expanded={shown}
      aria-controls={shown ? `${id}-popover` : undefined}
      title={
        IS_DEMO_MODE
          ? DEMO_WINDOW_HINT
          : `Recording window: ${describeWindow(recordingWindow)}`
      }
      disabled={off}
      onClick={() => {
        if (shown) setOpen(false);
        else openPopover();
      }}
      className={cn(
        "inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-md border px-2.5 font-mono text-[11px] disabled:cursor-not-allowed disabled:opacity-50",
        recordingWindow
          ? "border-violet-500/50 bg-violet-950/40 text-violet-200"
          : "border-line bg-canvas/60 text-slate-300 hover:bg-slate-800/60",
      )}
    >
      <Scissors className="size-3.5" aria-hidden="true" />
      {windowLabel(recordingWindow)}
    </button>
  );

  return (
    <div ref={rootRef} className="relative">
      {IS_DEMO_MODE ? (
        <span className="inline-flex" title={DEMO_WINDOW_HINT}>
          {button}
        </span>
      ) : (
        button
      )}
      {shown && (
        <div
          id={`${id}-popover`}
          role="dialog"
          aria-label="Recording window"
          className="absolute left-0 top-9 z-30 w-80 rounded-md border border-line bg-panel p-3 shadow-xl"
        >
          <form
            className="flex flex-col gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              apply();
            }}
          >
            <p className="text-[11px] leading-snug text-slate-400">
              The program runs natively up to the start and after the stop; only
              the steps in between are recorded. Hits count from the program&apos;s
              start; a loop header is hit once, on entering the loop.
            </p>
            {bound("start", "Start")}
            {bound("stop", "Stop")}
            {problem && (
              <p role="alert" className="text-[11px] text-amber-300">
                {problem}
              </p>
            )}
            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                className="cursor-pointer rounded border border-line px-2 py-0.5 text-xs text-slate-300 hover:bg-slate-800"
                onClick={() => {
                  workspaceStore.getState().setWindow(null);
                  setDraft(null);
                  setOpen(false);
                }}
              >
                Clear
              </button>
              <button
                type="submit"
                className="cursor-pointer rounded border border-sky-600/60 bg-sky-900/60 px-2 py-0.5 text-xs text-sky-100 hover:bg-sky-800/60"
              >
                Apply
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
