/**
 * Tabbed visualizer area. The tab follows what the current frame contains (arrays only
 * → arrays, heap structs only → graph) until the user picks one for this run. The
 * Memory audit and CPU & cache tabs hold the on-demand Valgrind reports (Memcheck,
 * Callgrind) and are only opened by the user.
 */
import { BarChart3, Gauge, ShieldAlert, Share2 } from "lucide-react";
import { useId, useState } from "react";
import { onRovingKeyDown, rovingTabIndex } from "../../components/rovingFocus";
import { cn } from "../../lib/cn";
import { IS_DEMO_MODE } from "../../lib/demoMode";
import { selectCurrentFrame, useTrace } from "../../session/traceStore";
import { useAudit } from "../../session/auditStore";
import { ArrayVisualizer } from "../arrays/ArrayVisualizer";
import { AuditPanel } from "../audit/AuditPanel";
import { auditIssueCount } from "../audit/auditModel";
import { DEMO_AUDIT_BODY, DEMO_AUDIT_TITLE, DEMO_PROFILE_BODY, DEMO_PROFILE_TITLE } from "../demo/demoCopy";
import { DemoBackendNotice } from "../demo/DemoBackendNotice";
import { GraphVisualizer } from "../graph/GraphVisualizer";
import { ProfilePanel } from "../profile/ProfilePanel";
import { suggestTab, type VisualizerTab } from "./suggestTab";

export function VisualizerPanel() {
  const frame = useTrace(selectCurrentFrame);
  const runId = useTrace((s) => s.runId);
  const [autoTab, setAutoTab] = useState<VisualizerTab>("arrays");
  const [pinned, setPinned] = useState<{ runId: number; tab: VisualizerTab } | null>(null);

  const arrayCount = frame?.arrays.length ?? 0;
  const graphCount = Math.max(frame?.graph.nodes.length ?? 0, frame?.logical_graph?.nodes.length ?? 0);
  const auditIssues = useAudit((s) => auditIssueCount(s.result));

  // Follow the data, but keep the last clear choice while a frame holds both kinds.
  const suggestion = suggestTab(arrayCount, graphCount);
  if (suggestion !== null && suggestion !== autoTab) setAutoTab(suggestion);
  const tab = pinned?.runId === runId ? pinned.tab : (suggestion ?? autoTab);

  const choose = (next: VisualizerTab) => {
    setPinned({ runId, tab: next });
  };
  const id = useId();
  const panelId = `${id}-panel`;
  const tabId = (name: VisualizerTab) => `${id}-tab-${name}`;
  const tabProps = (name: VisualizerTab) => ({
    id: tabId(name),
    panelId,
    active: tab === name,
    onClick: () => {
      choose(name);
    },
  });

  return (
    <section className="flex h-full min-h-0 flex-col bg-canvas">
      <div role="tablist" aria-label="Visualizers" onKeyDown={onRovingKeyDown} className="flex h-10 shrink-0 items-end gap-1 border-b border-line bg-panel px-2">
        <TabButton {...tabProps("arrays")} icon={<BarChart3 className="size-3.5" />} label="Arrays & matrices" count={arrayCount} tone="sky" />
        <TabButton {...tabProps("graph")} icon={<Share2 className="size-3.5" />} label="Pointers & graph" count={graphCount} tone="amber" />
        <TabButton {...tabProps("audit")} icon={<ShieldAlert className="size-3.5" />} label="Memory audit" count={auditIssues} tone="rose" />
        <TabButton {...tabProps("profile")} icon={<Gauge className="size-3.5" />} label="CPU & cache" count={0} tone="emerald" />
      </div>
      {/* Explicit flex sizing: each visualizer fills the panel with `min-h-0 flex-1`. */}
      <div id={panelId} role="tabpanel" aria-labelledby={tabId(tab)} className="relative flex min-h-0 flex-1 flex-col">
        {tab === "arrays" && <ArrayVisualizer key={`arrays-${String(runId)}`} />}
        {tab === "graph" && <GraphVisualizer key={`graph-${String(runId)}`} />}
        {/* The static demo has no backend: these tabs explain, and no request exists. */}
        {tab === "audit" &&
          (IS_DEMO_MODE ? <DemoBackendNotice icon={<ShieldAlert className="size-6 text-rose-300" />} title={DEMO_AUDIT_TITLE} body={DEMO_AUDIT_BODY} /> : <AuditPanel />)}
        {tab === "profile" &&
          (IS_DEMO_MODE ? <DemoBackendNotice icon={<Gauge className="size-6 text-emerald-300" />} title={DEMO_PROFILE_TITLE} body={DEMO_PROFILE_BODY} /> : <ProfilePanel />)}
      </div>
    </section>
  );
}

const TAB_TONES = {
  sky: { active: "border-sky-400 text-sky-300", badge: "border-sky-500/40 bg-sky-500/15 text-sky-300" },
  amber: { active: "border-amber-400 text-amber-300", badge: "border-amber-500/40 bg-amber-500/15 text-amber-300" },
  rose: { active: "border-rose-400 text-rose-300", badge: "border-rose-500/40 bg-rose-500/15 text-rose-300" },
  emerald: { active: "border-emerald-400 text-emerald-300", badge: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300" },
} as const;

interface TabButtonProps {
  id: string;
  panelId: string;
  active: boolean;
  onClick: () => void;
  icon: React.ReactNode;
  label: string;
  count: number;
  tone: keyof typeof TAB_TONES;
}

function TabButton({ id, panelId, active, onClick, icon, label, count, tone }: TabButtonProps) {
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
        "-mb-px flex h-9 cursor-pointer items-center gap-2 border-b-2 px-3 text-xs font-semibold transition-colors",
        active ? TAB_TONES[tone].active : "border-transparent text-slate-400 hover:text-slate-200",
      )}
    >
      {icon}
      <span>{label}</span>
      {count > 0 && (
        <span className={cn("rounded-full border px-1.5 font-mono text-[10px]", TAB_TONES[tone].badge)}>
          {count}
        </span>
      )}
    </button>
  );
}
