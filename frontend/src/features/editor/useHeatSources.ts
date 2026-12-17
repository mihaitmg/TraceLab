/**
 * The editor's heat strip and its toggle: execution heat from the recording, allocation
 * heat from a Memcheck audit, CPU heat (self `Ir` per line) from a Callgrind profile.
 * An on-demand source is offered only for a report of exactly the code and stdin on
 * screen (never in the static demo); once it goes stale or is cleared, the strip falls
 * back to execution heat.
 */
import { useEffect, useMemo } from "react";
import { IS_DEMO_MODE } from "../../lib/demoMode";
import { useAudit } from "../../session/auditStore";
import { editorStore, type HeatMode, useEditorRequests } from "../../session/editorStore";
import { isStale } from "../../session/onDemandStore";
import { useProfile } from "../../session/profileStore";
import { useProfileView } from "../../session/profileViewStore";
import { singleSourceMapper } from "../../session/sourceFiles";
import { allocationHeat } from "../audit/auditModel";
import { DEMO_AUDIT_UNAVAILABLE, DEMO_PROFILE_UNAVAILABLE } from "../demo/demoCopy";
import { effectiveMetric, type Metric, metricInfo } from "../profile/profileMetrics";
import { cpuHeat, hasLineCosts, isPartial } from "../profile/profileModel";
import type { HeatCell } from "./coverage";
import type { HeatModeToggleProps } from "./HeatModeToggle";

export const ALLOCATION_HEAT_HINT = "Run the Memory audit on this code to see allocation heat";
export const CPU_HEAT_HINT = "Run the CPU profile on this code to see CPU heat";

const REASONS: HeatModeToggleProps["unavailableReason"] = IS_DEMO_MODE
  ? { allocations: DEMO_AUDIT_UNAVAILABLE, cpu: DEMO_PROFILE_UNAVAILABLE }
  : { allocations: ALLOCATION_HEAT_HINT, cpu: CPU_HEAT_HINT };

/** The CPU heat toggle's title for the profile's active metric. */
export function cpuHeatTitle(metric: Metric): string {
  const info = metricInfo(metric);
  return `${info.needsCache ? `Simulated ${info.unit}` : "Instructions (Ir)"} Callgrind counted on each line`;
}

export interface HeatSources {
  /** The heat drawn: the mode picked, or execution heat when its report is missing or stale. */
  source: HeatMode;
  /** The on-demand source's cells; empty for execution heat, which the recording provides. */
  cells: HeatCell[];
  toggle: HeatModeToggleProps;
}

const NO_CELLS: HeatCell[] = [];

export function useHeatSources(code: string, stdin: string, sourceName: string): HeatSources {
  const audit = useAudit((s) => s.result);
  const auditSource = useAudit((s) => s.source);
  const profile = useProfile((s) => s.result);
  const profileSource = useProfile((s) => s.source);
  const mode = useEditorRequests((s) => s.heatMode);

  const audited = !IS_DEMO_MODE && audit !== null && !isStale({ source: auditSource }, code, stdin) ? audit : null;
  const profiled = !IS_DEMO_MODE && profile !== null && !isStale({ source: profileSource }, code, stdin) && hasLineCosts(profile) ? profile : null;
  const allocations = audited !== null && audited.heap_sites.length > 0;
  const cpu = profiled !== null;

  useEffect(() => {
    editorStore.getState().setHeatAvailable("allocations", allocations);
  }, [allocations]);
  useEffect(() => {
    editorStore.getState().setHeatAvailable("cpu", cpu);
  }, [cpu]);

  const allocationCells = useMemo(() => (audited ? allocationHeat(audited.heap_sites, sourceName, singleSourceMapper(sourceName)) : []), [audited, sourceName]);
  const metric = effectiveMetric(useProfileView((s) => s.metric), profiled);
  const cpuCells = useMemo(() => (profiled ? cpuHeat(profiled, sourceName, singleSourceMapper(sourceName), metric) : []), [profiled, sourceName, metric]);

  let source: HeatMode = "execution";
  let cells = NO_CELLS;
  if (mode === "allocations" && allocations) [source, cells] = ["allocations", allocationCells];
  if (mode === "cpu" && cpu) [source, cells] = ["cpu", cpuCells];
  return {
    source,
    cells,
    toggle: { available: { allocations, cpu }, unavailableReason: REASONS, cpuPartial: profiled !== null && isPartial(profiled), cpuTitle: cpuHeatTitle(metric) },
  };
}
