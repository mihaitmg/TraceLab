/** Inspector pill for the selected node; follows the node across steps. */
import { Info, X } from "lucide-react";
import { cn } from "../../lib/cn";
import { fieldRows } from "./fieldRows";
import type { ViewNode } from "./graphModel";
import { statusText } from "./graphText";

export function NodeDetails({ node, onClose }: { node: ViewNode; onClose: () => void }) {
  const released = node.release !== null;
  const status = statusText(node);
  return (
    <div className="absolute bottom-4 left-4 z-20 w-80 max-w-[calc(100%-2rem)] rounded-xl border border-sky-500/40 bg-slate-900/95 p-4 shadow-2xl backdrop-blur">
      <div className="mb-2.5 flex items-center justify-between border-b border-slate-800 pb-2">
        <div className="flex min-w-0 items-center gap-2">
          <Info className="size-4 shrink-0 text-sky-400" />
          <span className="truncate font-mono text-xs font-bold text-sky-300">{node.id}</span>
          <span
            className={cn(
              "shrink-0 rounded border px-1.5 py-0.5 font-mono text-[10px] font-bold",
              node.release === "tcache" ? "border-fuchsia-500/50 bg-fuchsia-500/20 text-fuchsia-300" : released ? "border-red-500/50 bg-red-500/20 text-red-300" : "border-emerald-500/40 bg-emerald-500/20 text-emerald-300",
            )}
          >
            {node.release === "tcache" ? "TCACHE" : released ? (node.dangling ? "FREED · DANGLING" : "FREED") : node.typeName || "struct"}
          </span>
        </div>
        <button type="button" onClick={onClose} aria-label="Close details" className="cursor-pointer text-slate-400 hover:text-white">
          <X className="size-4" />
        </button>
      </div>
      {status && <p className="mb-2 text-[11px] leading-snug text-slate-400">{status}</p>}
      {node.pointers.length > 0 && (
        <div className="mb-2.5 flex flex-wrap items-center gap-1.5">
          <span className="font-mono text-[11px] text-slate-400">Pointed at by:</span>
          {node.pointers.map((p) => (
            <span key={p} className="rounded border border-slate-700 bg-slate-800 px-1.5 font-mono text-[11px] text-sky-300">
              {p}
            </span>
          ))}
        </div>
      )}
      <div className="max-h-48 space-y-1.5 overflow-y-auto">
        {fieldRows(node.raw.fields).map((row) => (
          <div key={row.key} className="flex items-center justify-between gap-3 rounded border border-slate-800 bg-slate-950 px-2.5 py-1 font-mono text-xs">
            <span className="text-sky-400">{row.key}</span>
            <span className={cn("truncate font-semibold", released ? "text-red-400 line-through" : row.kind === "null" ? "text-slate-500" : row.kind === "pointer" ? "text-amber-300" : "text-emerald-400")}>
              {row.kind === "null" ? "⏚ NULL" : row.value}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
