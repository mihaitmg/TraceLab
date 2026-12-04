/** Floating HTML badges above nodes: stack pointers (`head ↓`) and freed-state tags. */
import { AlertOctagon } from "lucide-react";
import { badgeClass } from "../../components/badgePalette";
import { cn } from "../../lib/cn";
import type { ViewNode } from "./graphModel";
import { pointerText, releaseTag } from "./graphText";
import type { Point } from "./layouts";

export function PointerBadges({ nodes, anchors }: { nodes: readonly ViewNode[]; anchors: ReadonlyMap<string, Point> }) {
  return (
    <div className="pointer-events-none absolute inset-0 z-10 overflow-hidden" aria-hidden="true">
      {nodes.map((node) => {
        const anchor = anchors.get(node.id);
        const tag = releaseTag(node.release, node.dangling);
        if (!anchor || (tag === null && node.pointers.length === 0)) return null;
        return (
          <div
            key={node.id}
            style={{ transform: `translate(${String(Math.round(anchor.x))}px, ${String(Math.round(anchor.y - 6))}px) translate(-50%, -100%)` }}
            className="absolute left-0 top-0 flex flex-col items-center gap-1"
          >
            {tag && (
              <div
                className={cn(
                  "flex items-center gap-1 whitespace-nowrap rounded border px-2 py-0.5 font-mono text-[10px] font-extrabold tracking-tight shadow-lg",
                  node.release === "tcache" ? "border-fuchsia-500 bg-fuchsia-950/95 text-fuchsia-200" : "border-red-500 bg-red-950/95 text-red-200",
                )}
              >
                <AlertOctagon className={cn("size-3 shrink-0", node.release === "tcache" ? "text-fuchsia-400" : "text-red-400")} />
                <span>{tag}</span>
              </div>
            )}
            {node.pointers.length > 0 && (
              <div className="flex items-center gap-1">
                {node.pointers.map((name) => (
                  <span key={name} className={cn("whitespace-nowrap rounded-full border px-2 py-0.5 font-mono text-[11px] font-extrabold", badgeClass(name.replace(/→$/, "")))}>
                    {pointerText(name)}
                  </span>
                ))}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
