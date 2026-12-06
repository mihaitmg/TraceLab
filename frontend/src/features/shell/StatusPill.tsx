import { AlertTriangle, CheckCircle2, CircleDashed, FileInput, Loader2, Radio, XCircle } from "lucide-react";
import { cn } from "../../lib/cn";
import { IS_DEMO_MODE } from "../../lib/demoMode";
import { useTrace } from "../../session/traceStore";
import { DEMO_LOADING_LABEL, DEMO_REPLAY_LABEL } from "../demo/demoCopy";
import { useDemo } from "../demo/demoLoader";

export function StatusPill() {
  const status = useTrace((s) => s.status);
  const frames = useTrace((s) => s.frames.length);
  const retry = useTrace((s) => s.retry);
  const completion = useTrace((s) => s.completion);
  const origin = useTrace((s) => s.origin);
  const demoLoading = useDemo((s) => IS_DEMO_MODE && s.status === "loading");

  const view = (() => {
    if (demoLoading) {
      return { icon: <Loader2 className="size-3.5 animate-spin" />, text: DEMO_LOADING_LABEL, tone: "border-sky-700/70 text-sky-300" };
    }
    if (origin === "import") {
      const signal = completion?.signal ? ` · ${completion.signal}` : "";
      const label = IS_DEMO_MODE ? DEMO_REPLAY_LABEL : "Imported";
      return { icon: <FileInput className="size-3.5" />, text: `${label} · ${String(frames)} steps${signal}`, tone: "border-sky-600/70 text-sky-200" };
    }
    switch (status) {
      case "idle":
        return { icon: <CircleDashed className="size-3.5" />, text: "Ready", tone: "border-slate-700 text-slate-400" };
      case "connecting":
        return {
          icon: <Loader2 className="size-3.5 animate-spin" />,
          text: retry ? `Reconnecting ${String(retry.attempt)}/${String(retry.maxAttempts)}…` : "Compiling…",
          tone: "border-sky-700/70 text-sky-300",
        };
      case "streaming":
        return { icon: <Radio className="size-3.5 animate-pulse" />, text: `Tracing · ${String(frames)} steps`, tone: "border-sky-600/70 text-sky-200" };
      case "completed":
        return completion?.signal
          ? { icon: <AlertTriangle className="size-3.5" />, text: `${completion.signal} · ${String(frames)} steps`, tone: "border-rose-600/70 text-rose-200" }
          : { icon: <CheckCircle2 className="size-3.5" />, text: `Finished · ${String(frames)} steps`, tone: "border-emerald-600/60 text-emerald-200" };
      case "failed":
        return { icon: <XCircle className="size-3.5" />, text: frames > 0 ? `Stopped · ${String(frames)} steps` : "Failed", tone: "border-rose-600/70 text-rose-200" };
      case "cancelled":
        return { icon: <XCircle className="size-3.5" />, text: `Stopped · ${String(frames)} steps`, tone: "border-amber-600/60 text-amber-200" };
    }
  })();

  return (
    <span role="status" className={cn("inline-flex items-center gap-1.5 rounded-full border bg-slate-900/80 px-2.5 py-1 font-mono text-[11px]", view.tone)}>
      {view.icon}
      {view.text}
    </span>
  );
}
