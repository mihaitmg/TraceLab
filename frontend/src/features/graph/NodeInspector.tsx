/**
 * Selected-node inspector: full address, C type, lifecycle state, all fields, and the
 * locals and struct fields that reference the node. Follows the node across steps;
 * referencing blocks and pointer fields that target drawn nodes are clickable.
 */
import { ArrowRight, CornerDownLeft, Info, MapPin, X } from "lucide-react";
import { badgeClass } from "../../components/badgePalette";
import { cn } from "../../lib/cn";
import { editorStore } from "../../session/editorStore";
import type { ViewGraph, ViewNode } from "./graphModel";
import { pointerText } from "./graphText";
import { inspectNode, type InspectorField, type Lifecycle, type SiteLink } from "./nodeInspection";

const STATE_STYLES: Readonly<Record<Lifecycle, string>> = {
  LIVE: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300",
  FREED: "border-red-500/50 bg-red-500/20 text-red-300",
  DANGLING: "border-amber-500/50 bg-amber-500/20 text-amber-300",
  TCACHE: "border-fuchsia-500/50 bg-fuchsia-500/20 text-fuchsia-300",
  LEAKED: "border-orange-500/50 bg-orange-500/20 text-orange-300",
};

export interface NodeInspectorProps {
  node: ViewNode;
  graph: Pick<ViewGraph, "nodes" | "edges">;
  onSelect: (id: string) => void;
  onClose: () => void;
}

export function NodeInspector({ node, graph, onSelect, onClose }: NodeInspectorProps) {
  const info = inspectNode(node, graph);
  const released = node.release !== null;
  return (
    <section
      aria-label="Selected node"
      className="absolute bottom-4 left-4 z-20 flex max-h-[min(60%,26rem)] w-96 max-w-[calc(100%-2rem)] flex-col rounded-xl border border-sky-500/40 bg-slate-900/95 shadow-2xl backdrop-blur"
    >
      <header className="flex items-start justify-between gap-2 border-b border-slate-800 px-4 pb-2.5 pt-3">
        <div className="min-w-0">
          <div className="flex min-w-0 items-center gap-2">
            <Info className="size-4 shrink-0 text-sky-400" />
            <span className="truncate font-mono text-xs font-bold text-sky-200" title={info.address ?? info.heading}>
              {info.heading}
            </span>
          </div>
          <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
            <span className="rounded border border-slate-700 bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-200" title="C type from DWARF">
              {info.typeName}
            </span>
            {info.states.map((state) => (
              <span key={state} className={cn("rounded border px-1.5 py-0.5 font-mono text-[10px] font-bold", STATE_STYLES[state])}>
                {state}
              </span>
            ))}
          </div>
        </div>
        <button type="button" onClick={onClose} aria-label="Close node inspector" className="cursor-pointer rounded p-0.5 text-slate-400 hover:bg-slate-800 hover:text-white">
          <X className="size-4" />
        </button>
      </header>

      <div className="min-h-0 space-y-3 overflow-y-auto px-4 py-3">
        {info.note && <p className="text-[11px] leading-snug text-slate-400">{info.note}</p>}
        {(info.origin ?? info.loss) && (
          <div className="space-y-1">
            {info.origin && <SiteButton site={info.origin} tone="text-sky-300" />}
            {info.loss && <SiteButton site={info.loss} tone="text-orange-300" />}
          </div>
        )}

        <Section title="Referenced by" empty={info.locals.length === 0 && info.incoming.length === 0 ? "No local or struct pointer references this node." : null}>
          {info.locals.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5">
              {info.locals.map((name) => (
                <span key={name} className={cn("rounded-full border px-2 py-0.5 font-mono text-[11px] font-bold", badgeClass(name.replace(/→$/, "")))} title="Stack variable or table slot">
                  {pointerText(name)}
                </span>
              ))}
            </div>
          )}
          {info.incoming.length > 0 && (
            <ul className="space-y-1">
              {info.incoming.map((ref, i) => (
                <li key={`${ref.sourceId}:${ref.field}:${String(i)}`}>
                  <button
                    type="button"
                    onClick={() => {
                      onSelect(ref.sourceId);
                    }}
                    className={cn(
                      "flex w-full cursor-pointer items-center gap-2 rounded border px-2 py-1 text-left font-mono text-[11px] transition-colors hover:border-sky-500/60 hover:bg-slate-800",
                      ref.active ? "border-amber-500/50 bg-amber-950/30" : "border-slate-800 bg-slate-950",
                    )}
                    title={`Select ${ref.source}`}
                  >
                    <CornerDownLeft className="size-3 shrink-0 text-slate-500" />
                    <span className={cn("truncate", ref.fromReleased ? "text-red-300 line-through" : "text-sky-300")}>{ref.source}</span>
                    <span className="shrink-0 text-slate-500">.</span>
                    <span className="truncate font-semibold text-amber-200">{ref.field || "(pointer)"}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </Section>

        <Section title="Fields" empty={info.fields.length === 0 ? "No readable fields." : null}>
          <div className="space-y-1">
            {info.fields.map((row) => (
              <FieldLine key={row.key} row={row} released={released} onSelect={onSelect} />
            ))}
          </div>
        </Section>
      </div>
    </section>
  );
}

function SiteButton({ site, tone }: { site: SiteLink; tone: string }) {
  const line = site.line;
  if (line === null) {
    return (
      <p className={cn("flex w-full items-center gap-1.5 rounded border border-slate-800 bg-slate-950 px-2 py-1 font-mono text-[11px]", tone)}>
        <MapPin className="size-3 shrink-0 opacity-40" aria-hidden="true" />
        <span className="truncate">{site.text}</span>
      </p>
    );
  }
  return (
    <button
      type="button"
      onClick={() => {
        editorStore.getState().revealLine(line, "warning");
      }}
      className={cn("flex w-full cursor-pointer items-center gap-1.5 rounded border border-slate-800 bg-slate-950 px-2 py-1 text-left font-mono text-[11px] transition-colors hover:border-sky-500/60 hover:bg-slate-800", tone)}
      title={`Show line ${String(line)} in the editor`}
    >
      <MapPin className="size-3 shrink-0" aria-hidden="true" />
      <span className="truncate">{site.text}</span>
    </button>
  );
}

function Section({ title, empty, children }: { title: string; empty: string | null; children: React.ReactNode }) {
  return (
    <div>
      <h4 className="mb-1.5 font-mono text-[10px] font-semibold uppercase tracking-wider text-slate-500">{title}</h4>
      {empty ? <p className="text-[11px] text-slate-500">{empty}</p> : children}
    </div>
  );
}

function FieldLine({ row, released, onSelect }: { row: InspectorField; released: boolean; onSelect: (id: string) => void }) {
  const tone = released ? "text-red-400 line-through" : row.kind === "null" ? "text-slate-500" : row.kind === "pointer" ? "text-amber-300" : "text-emerald-400";
  const value = row.kind === "null" ? "⏚ NULL" : row.value;
  return (
    <div className="flex items-center justify-between gap-3 rounded border border-slate-800 bg-slate-950 px-2.5 py-1 font-mono text-xs">
      <span className="shrink-0 text-sky-400">{row.key}</span>
      {row.targetId ? (
        <button
          type="button"
          onClick={() => {
            if (row.targetId) onSelect(row.targetId);
          }}
          className={cn("flex min-w-0 cursor-pointer items-center gap-1 font-semibold underline decoration-dotted underline-offset-2 hover:text-amber-100", tone)}
          title={`Select the block at ${row.value}`}
        >
          <ArrowRight className="size-3 shrink-0" />
          <span className="truncate">{value}</span>
        </button>
      ) : (
        <span className={cn("min-w-0 truncate font-semibold", tone)} title={row.value}>
          {value}
        </span>
      )}
    </div>
  );
}
