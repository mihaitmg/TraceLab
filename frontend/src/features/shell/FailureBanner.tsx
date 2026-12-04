import { AlertCircle, RotateCcw, X } from "lucide-react";
import { cn } from "../../lib/cn";
import { traceStore, useTrace } from "../../session/traceStore";

export function FailureBanner() {
  const failure = useTrace((s) => s.failure);
  const frames = useTrace((s) => s.frames.length);
  if (!failure) return null;
  const { rerun, dismissFailure } = traceStore.getState();
  const compile = failure.kind === "compile";

  return (
    <div role="alert" className={cn("flex shrink-0 items-start gap-3 border-b px-4 py-2.5", compile ? "border-amber-600/60 bg-amber-950/70" : "border-rose-600/60 bg-rose-950/80")}>
      <AlertCircle className={cn("mt-0.5 size-4 shrink-0", compile ? "text-amber-300" : "text-rose-300")} />
      <div className="min-w-0 flex-1">
        <p className={cn("text-xs font-semibold", compile ? "text-amber-100" : "text-rose-100")}>
          {failure.title}
          {frames > 0 && failure.kind === "runtime" && <span className="ml-2 font-normal text-rose-200/80">The {frames} recorded steps remain available for replay.</span>}
        </p>
        <pre className="mt-1 max-h-40 overflow-auto whitespace-pre-wrap font-mono text-[11px] leading-relaxed text-slate-200">{failure.detail}</pre>
      </div>
      {failure.kind === "connection" && (
        <button type="button" onClick={rerun} className="inline-flex shrink-0 cursor-pointer items-center gap-1 rounded-md border border-rose-400/60 px-2 py-1 text-xs text-rose-100 hover:bg-rose-900">
          <RotateCcw className="size-3" /> Retry
        </button>
      )}
      <button type="button" onClick={dismissFailure} aria-label="Dismiss" className="shrink-0 cursor-pointer rounded p-1 text-slate-300 hover:bg-white/10">
        <X className="size-4" />
      </button>
    </div>
  );
}
