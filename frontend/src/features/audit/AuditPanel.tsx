/**
 * Memory Audit tab: runs the program once under Valgrind Memcheck (`POST /api/audit`)
 * and shows the verdict, leak and heap summary cards, diagnostics grouped by category
 * with their stack traces (user frames jump to the line in the editor), and the raw
 * Memcheck report in a collapsible drawer.
 */
import { AlertTriangle, ChevronDown, ChevronRight, Loader2, Play, ShieldAlert, ShieldCheck, ShieldX, Square, Terminal, TimerOff } from "lucide-react";
import { useState } from "react";
import type { AuditResponse, ValgrindDiagnostic } from "../../api/contracts";
import { EmptyState } from "../../components/EmptyState";
import { IconButton } from "../../components/IconButton";
import { cn } from "../../lib/cn";
import { auditStore, isStale, useAudit } from "../../session/auditStore";
import { editorStore } from "../../session/editorStore";
import { useWorkspace } from "../../session/workspaceStore";
import {
  type DiagnosticCategory,
  type Tone,
  categorize,
  errorCount,
  formatBytes,
  formatCount,
  heapBalance,
  isLeak,
  isUserFrame,
  kindLabel,
  leakCategories,
  plural,
  userLocation,
  verdictOf,
} from "./auditModel";

const TONE_CARD: Readonly<Record<Tone, string>> = {
  rose: "border-rose-500/60 bg-rose-950/40 text-rose-200",
  orange: "border-orange-500/60 bg-orange-950/40 text-orange-200",
  amber: "border-amber-500/60 bg-amber-950/40 text-amber-200",
  sky: "border-sky-500/60 bg-sky-950/40 text-sky-200",
  emerald: "border-emerald-500/50 bg-emerald-950/30 text-emerald-200",
  slate: "border-line bg-panel text-slate-300",
};

const TONE_TEXT: Readonly<Record<Tone, string>> = {
  rose: "text-rose-300",
  orange: "text-orange-300",
  amber: "text-amber-300",
  sky: "text-sky-300",
  emerald: "text-emerald-300",
  slate: "text-slate-300",
};

function jumpTo(line: number, leak: boolean) {
  editorStore.getState().revealLine(line, leak ? "warning" : "error");
}

export function AuditPanel() {
  const status = useAudit((s) => s.status);
  const result = useAudit((s) => s.result);
  const failure = useAudit((s) => s.failure);
  const durationMs = useAudit((s) => s.durationMs);
  const source = useAudit((s) => s.source);
  const code = useWorkspace((s) => s.code);
  const stdin = useWorkspace((s) => s.stdin);
  const stale = isStale({ source }, code, stdin);
  const running = status === "running";

  const run = () => {
    auditStore.getState().run(code, stdin);
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-line bg-panel/60 px-3 py-2">
        <div className="mr-auto flex min-w-0 items-center gap-2">
          <ShieldAlert className="size-4 shrink-0 text-sky-400" />
          <h2 className="truncate font-mono text-xs font-bold text-slate-200">Valgrind Memcheck</h2>
          {result && !running && durationMs !== null && <span className="hidden font-mono text-[11px] text-slate-500 sm:inline">{(durationMs / 1000).toFixed(1)} s</span>}
          {stale && result && (
            <span className="rounded border border-amber-500/50 bg-amber-950/50 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-amber-200" title="The source or stdin changed since this report was produced">
              outdated: source changed
            </span>
          )}
        </div>
        {running ? (
          <IconButton tone="danger" showLabel label="Cancel audit" icon={<Square className="size-3.5" />} onClick={auditStore.getState().cancel} />
        ) : (
          <IconButton tone="primary" showLabel label={result ? "Re-run audit" : "Run audit"} icon={<Play className="size-3.5" />} onClick={run} disabled={code.trim() === ""} />
        )}
      </div>

      <div className="relative min-h-0 flex-1 overflow-y-auto">
        {running && (
          <div role="status" className="flex items-center gap-2 border-b border-sky-500/30 bg-sky-950/40 px-4 py-2 text-xs text-sky-200">
            <Loader2 className="size-3.5 animate-spin" /> Running the program under Valgrind Memcheck…
          </div>
        )}
        {failure && (
          <div role="alert" className="flex items-start gap-2 border-b border-rose-500/40 bg-rose-950/50 px-4 py-2.5 text-xs text-rose-200">
            <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
            <div>
              <p className="font-semibold">{failure.title}</p>
              <p className="text-rose-300/90">{failure.detail}</p>
            </div>
          </div>
        )}
        {result ? (
          <AuditReport result={result} />
        ) : (
          !running && (
            <EmptyState icon={<ShieldCheck className="size-10" strokeWidth={1.5} />} title="No memory audit yet">
              Run the program once under Valgrind Memcheck to find invalid reads and writes, bad frees, uninitialised values and leaks (definitely, indirectly
              and possibly lost, still reachable). Diagnostics link back to the source line.
            </EmptyState>
          )
        )}
      </div>
    </div>
  );
}

export function AuditReport({ result }: { result: AuditResponse }) {
  const verdict = verdictOf(result);
  const completed = result.status === "completed";
  return (
    <div className="flex flex-col gap-4 p-4">
      <VerdictBanner tone={verdict.tone} title={verdict.title} detail={verdict.detail} />
      {result.status === "compile_error" && result.compile_error && (
        <pre className="overflow-x-auto whitespace-pre-wrap rounded-lg border border-rose-500/40 bg-canvas p-3 font-mono text-xs text-rose-200">{result.compile_error}</pre>
      )}
      {completed && <SummaryCards result={result} />}
      {completed && <DiagnosticList categories={categorize(result.errors)} />}
      <OutputDrawer title="Program output (stdout)" text={result.stdout} />
      {result.stderr.trim() !== "" && <OutputDrawer title="Program errors (stderr)" text={result.stderr} />}
      <OutputDrawer title="Raw Valgrind report" text={result.log} icon={<Terminal className="size-3.5 text-sky-400" />} />
    </div>
  );
}

function VerdictBanner({ tone, title, detail }: { tone: "clean" | "issues" | "warning" | "failed"; title: string; detail: string }) {
  const styles = {
    clean: { box: "border-emerald-500/50 bg-emerald-950/35 text-emerald-100", icon: <ShieldCheck className="size-6 text-emerald-400" />, tag: "HEAP CLEAN" },
    issues: { box: "border-rose-500/60 bg-rose-950/40 text-rose-100", icon: <ShieldAlert className="size-6 text-rose-400" />, tag: "ERRORS / LEAKS" },
    warning: { box: "border-amber-500/60 bg-amber-950/40 text-amber-100", icon: <TimerOff className="size-6 text-amber-400" />, tag: "INCOMPLETE" },
    failed: { box: "border-rose-500/60 bg-rose-950/40 text-rose-100", icon: <ShieldX className="size-6 text-rose-400" />, tag: "NOT AUDITED" },
  }[tone];
  return (
    <section aria-label="Audit verdict" className={cn("flex items-center gap-3 rounded-xl border p-4 shadow-lg", styles.box)}>
      <span className="shrink-0">{styles.icon}</span>
      <div className="min-w-0 flex-1">
        <h3 className="font-mono text-sm font-extrabold tracking-tight">{title}</h3>
        {detail && <p className="mt-0.5 text-xs opacity-85">{detail}</p>}
      </div>
      <span className="shrink-0 rounded-full border border-current/40 px-2.5 py-0.5 font-mono text-[10px] font-extrabold">{styles.tag}</span>
    </section>
  );
}

function SummaryCards({ result }: { result: AuditResponse }) {
  const heap = heapBalance(result);
  const errors = errorCount(result.errors);
  return (
    <section aria-label="Audit summary" className="flex flex-col gap-3">
      <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
        {leakCategories(result.leak_summary).map((category) => {
          const leaked = category.bytes > 0 || category.blocks > 0;
          return (
            <div key={category.key} title={category.description} className={cn("rounded-lg border p-3", leaked ? TONE_CARD[category.tone] : "border-line bg-panel text-slate-400")}>
              <div className="font-mono text-[10px] font-semibold uppercase tracking-wider opacity-85">{category.label}</div>
              <div className={cn("mt-1 font-mono text-lg font-extrabold", leaked ? TONE_TEXT[category.tone] : "text-slate-300")}>{formatBytes(category.bytes)}</div>
              <div className="font-mono text-[11px] opacity-75">in {plural(category.blocks, "block")}</div>
            </div>
          );
        })}
      </div>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <div className="rounded-lg border border-line bg-panel p-3">
          <div className="font-mono text-[10px] font-semibold uppercase tracking-wider text-slate-400">Allocs / frees</div>
          <div className="mt-1 font-mono text-lg font-extrabold text-slate-100">
            {formatCount(heap.allocs)} / {formatCount(heap.frees)}
          </div>
          <div className="mt-2 h-1.5 overflow-hidden rounded-full border border-line bg-canvas" aria-label={`${String(heap.freedPercent)}% of allocations freed`}>
            <div className={cn("h-full", heap.unfreed === 0 ? "bg-emerald-400" : "bg-amber-400")} style={{ width: `${String(heap.freedPercent)}%` }} />
          </div>
          <div className="mt-1 font-mono text-[11px] text-slate-500">
            {formatBytes(heap.bytesAllocated)} allocated{heap.unfreed > 0 ? ` · ${plural(heap.unfreed, "block")} never freed` : ""}
          </div>
        </div>
        <div className="rounded-lg border border-line bg-panel p-3">
          <div className="font-mono text-[10px] font-semibold uppercase tracking-wider text-slate-400">In use at exit</div>
          <div className={cn("mt-1 font-mono text-lg font-extrabold", heap.inUseBytes === 0 ? "text-emerald-300" : "text-rose-300")}>{formatBytes(heap.inUseBytes)}</div>
          <div className="font-mono text-[11px] text-slate-500">in {plural(heap.inUseBlocks, "block")}</div>
        </div>
        <div className={cn("rounded-lg border p-3", errors > 0 ? TONE_CARD.rose : "border-line bg-panel")}>
          <div className="font-mono text-[10px] font-semibold uppercase tracking-wider text-slate-400">Memory errors</div>
          <div className={cn("mt-1 font-mono text-lg font-extrabold", errors > 0 ? "text-rose-300" : "text-emerald-300")}>{formatCount(errors)}</div>
          <div className="font-mono text-[11px] text-slate-500">invalid accesses, frees, uninitialised reads</div>
        </div>
      </div>
    </section>
  );
}

function DiagnosticList({ categories }: { categories: DiagnosticCategory[] }) {
  if (categories.length === 0) return null;
  return (
    <section aria-label="Diagnostics" className="flex flex-col gap-4">
      {categories.map((category) => (
        <div key={category.key} className="flex flex-col gap-2">
          <h4 className="flex items-baseline gap-2">
            <span className={cn("font-mono text-xs font-bold uppercase tracking-wider", TONE_TEXT[category.tone])}>{category.title}</span>
            <span className="rounded-full border border-line bg-panel px-1.5 font-mono text-[10px] text-slate-300">{category.diagnostics.length}</span>
            <span className="truncate text-[11px] text-slate-500">{category.description}</span>
          </h4>
          {category.diagnostics.map((diagnostic) => (
            <DiagnosticCard key={diagnostic.id} diagnostic={diagnostic} tone={category.tone} />
          ))}
        </div>
      ))}
    </section>
  );
}

function DiagnosticCard({ diagnostic, tone }: { diagnostic: ValgrindDiagnostic; tone: Tone }) {
  const leak = isLeak(diagnostic);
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
              jumpTo(location.line, leak);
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
      {diagnostic.aux.map((aux, i) => (
        <p key={i} className="mt-1 border-l-2 border-amber-500/50 pl-2 font-mono text-[11px] text-amber-200/90">
          {aux.text}
        </p>
      ))}
      {diagnostic.stack.length > 0 && (
        <ol aria-label="Stack trace" className="mt-2 space-y-0.5 rounded-md border border-line bg-canvas p-1.5 font-mono text-[11px]">
          {diagnostic.stack.map((frame, i) => {
            const user = isUserFrame(frame);
            const where = frame.file ? `${frame.file}${frame.line > 0 ? `:${String(frame.line)}` : ""}` : frame.ip;
            return (
              <li key={`${frame.ip}:${String(i)}`}>
                {user ? (
                  <button
                    type="button"
                    onClick={() => {
                      jumpTo(frame.line, leak);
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
      )}
    </article>
  );
}

function OutputDrawer({ title, text, icon }: { title: string; text: string; icon?: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  const empty = text.trim() === "";
  return (
    <section className="overflow-hidden rounded-lg border border-line bg-panel">
      <button
        type="button"
        aria-expanded={open}
        disabled={empty}
        onClick={() => {
          setOpen((v) => !v);
        }}
        className="flex w-full cursor-pointer items-center gap-2 px-3 py-2 text-left font-mono text-xs font-semibold text-slate-300 transition-colors hover:bg-panel-raised disabled:cursor-default disabled:text-slate-500 disabled:hover:bg-transparent"
      >
        {open ? <ChevronDown className="size-3.5" /> : <ChevronRight className="size-3.5" />}
        {icon}
        <span>{title}</span>
        {empty && <span className="ml-auto font-normal">(empty)</span>}
      </button>
      {open && !empty && <pre className="max-h-96 overflow-auto whitespace-pre-wrap border-t border-line bg-canvas p-3 font-mono text-[11px] leading-relaxed text-slate-300">{text}</pre>}
    </section>
  );
}
