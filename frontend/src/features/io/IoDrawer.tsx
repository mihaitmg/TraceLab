/**
 * Program I/O: stdout replayed up to the current step, stdin sent with the next run,
 * and the exit status once the program has finished. The two views are tabs over one
 * panel, which collapses to the tab bar.
 */
import { ChevronDown, ChevronUp, Keyboard, TerminalSquare } from "lucide-react";
import { useEffect, useId, useMemo, useRef, useState } from "react";
import { onRovingKeyDown, rovingTabIndex } from "../../components/rovingFocus";
import { cn } from "../../lib/cn";
import { IS_DEMO_MODE } from "../../lib/demoMode";
import { stdoutUpTo } from "../../session/navigation";
import { useTrace } from "../../session/traceStore";
import { useWorkspace, workspaceStore } from "../../session/workspaceStore";
import { DEMO_STDIN_HINT, DEMO_STDIN_PLACEHOLDER } from "../demo/demoCopy";

type IoTab = "stdout" | "stdin";

const utf8 = new TextEncoder();

export function IoDrawer() {
  const [tab, setTab] = useState<IoTab>("stdout");
  const [open, setOpen] = useState(true);
  const frames = useTrace((s) => s.frames);
  const cursor = useTrace((s) => s.cursor);
  const completion = useTrace((s) => s.completion);
  const status = useTrace((s) => s.status);
  const stdin = useWorkspace((s) => s.stdin);
  const output = useMemo(() => stdoutUpTo(frames, cursor, completion), [frames, cursor, completion]);
  // A run that recorded no frame (its window never opened) is at its end from the start.
  const atEnd = frames.length === 0 || cursor >= frames.length - 1;
  const outRef = useRef<HTMLPreElement | null>(null);
  const id = useId();
  const panelId = `${id}-panel`;
  const tabId = (name: IoTab) => `${id}-tab-${name}`;
  const show = (name: IoTab) => {
    setTab(name);
    setOpen(true);
  };

  useEffect(() => {
    const el = outRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [output]);

  const exitBadge = (() => {
    if (status !== "completed" || !completion || !atEnd) return null;
    if (completion.signal) {
      return <span className="rounded border border-rose-500/60 bg-rose-950/80 px-1.5 py-0.5 text-rose-200">terminated by {completion.signal}</span>;
    }
    const ok = completion.exit_code === 0;
    return (
      <span className={cn("rounded border px-1.5 py-0.5", ok ? "border-emerald-500/50 bg-emerald-950/70 text-emerald-200" : "border-amber-500/60 bg-amber-950/70 text-amber-200")}>
        exit code {completion.exit_code ?? "?"}
      </span>
    );
  })();

  return (
    <section className={cn("flex shrink-0 flex-col border-t border-line bg-panel", open ? "h-44" : "h-9")}>
      <header className="flex h-9 shrink-0 items-center gap-1 border-b border-line/70 px-2">
        <div role="tablist" aria-label="Program I/O" onKeyDown={onRovingKeyDown} className="flex items-center gap-1">
          <TabButton id={tabId("stdout")} panelId={open ? panelId : undefined} active={tab === "stdout"} onClick={() => { show("stdout"); }} icon={<TerminalSquare className="size-3.5" />} label="Output" />
          <TabButton
            id={tabId("stdin")}
            panelId={open ? panelId : undefined}
            active={tab === "stdin"}
            onClick={() => { show("stdin"); }}
            icon={<Keyboard className="size-3.5" />}
            label="Input (stdin)"
            badge={stdin !== "" ? `${String(utf8.encode(stdin).length)} B` : undefined}
          />
        </div>
        <div className="ml-auto flex items-center gap-2 font-mono text-[11px]">
          {exitBadge}
          <button
            type="button"
            className="cursor-pointer rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-200"
            aria-label={open ? "Collapse I/O panel" : "Expand I/O panel"}
            aria-expanded={open}
            aria-controls={open ? panelId : undefined}
            onClick={() => { setOpen((v) => !v); }}
          >
            {open ? <ChevronDown className="size-4" /> : <ChevronUp className="size-4" />}
          </button>
        </div>
      </header>
      {open && (
        <div id={panelId} role="tabpanel" aria-labelledby={tabId(tab)} className="flex min-h-0 flex-1 flex-col">
          {tab === "stdout" ? (
            <pre ref={outRef} className="min-h-0 flex-1 overflow-auto whitespace-pre-wrap px-3 py-2 font-mono text-xs leading-relaxed text-slate-200">
              {output || <span className="text-slate-400">{frames.length === 0 ? "Run the program to see its output here." : "No output yet at this step."}</span>}
            </pre>
          ) : (
            <textarea
              className="min-h-0 flex-1 resize-none bg-transparent px-3 py-2 font-mono text-xs text-slate-200 outline-none placeholder:text-slate-600 focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-sky-400"
              aria-label="Program input (stdin)"
              spellCheck={false}
              // The static demo replays recorded traces: their stdin is part of the recording.
              readOnly={IS_DEMO_MODE}
              title={IS_DEMO_MODE ? DEMO_STDIN_HINT : undefined}
              placeholder={IS_DEMO_MODE ? DEMO_STDIN_PLACEHOLDER : "Text piped to the program's stdin on the next run (scanf, getchar, fgets)…"}
              value={stdin}
              onChange={(e) => { workspaceStore.getState().setStdin(e.target.value); }}
            />
          )}
        </div>
      )}
    </section>
  );
}

interface TabButtonProps {
  id: string;
  /** The panel the tab shows; none while the drawer is collapsed and the panel unmounted. */
  panelId: string | undefined;
  active: boolean;
  onClick: () => void;
  icon: React.ReactNode;
  label: string;
  badge?: string | undefined;
}

function TabButton({ id, panelId, active, onClick, icon, label, badge }: TabButtonProps) {
  return (
    <button
      id={id}
      type="button"
      role="tab"
      aria-selected={active}
      aria-controls={panelId}
      tabIndex={rovingTabIndex(active)}
      onClick={onClick}
      className={cn(
        "flex h-7 cursor-pointer items-center gap-1.5 rounded-md px-2 text-xs font-medium transition-colors",
        active ? "bg-slate-800 text-sky-300" : "text-slate-400 hover:text-slate-200",
      )}
    >
      {icon}
      <span>{label}</span>
      {badge && <span className="rounded bg-slate-700/80 px-1 font-mono text-[10px] text-slate-300">{badge}</span>}
    </button>
  );
}
