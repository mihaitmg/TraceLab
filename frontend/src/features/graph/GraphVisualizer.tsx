/**
 * Pointer & logical graph visualizer: the backend's logical projection (`G = (V, E)`)
 * or the physical heap mesh, laid out by detected topology (or a manual override) and
 * reconciled in place between steps.
 */
import { Share2 } from "lucide-react";
import { useCallback, useMemo, useRef, useState } from "react";
import { EmptyState } from "../../components/EmptyState";
import { selectFrameNear, useTrace } from "../../session/traceStore";
import type { Insets } from "./cyRenderer";
import { GraphLegend } from "./GraphLegend";
import { GraphToolbar } from "./GraphToolbar";
import { GRACE_FRAMES, buildViewGraph, logicalPayload, neighbourShapes, structureKey, type ViewMode } from "./graphModel";
import { chooseStrategy, majority, smoothStrategy, type LayoutMode } from "./layouts";
import { NodeInspector } from "./NodeInspector";
import { PointerBadges } from "./PointerBadges";
import { detectTopology } from "./topology";
import { useGraphCanvas } from "./useGraphCanvas";

/** Room above the topmost cards for their floating badges (`[FREED]`, `head ↓`). */
export const BADGE_ALLOWANCE = 44;
/** Space between the framed graph and the legend in the bottom corner. */
const LEGEND_CLEARANCE = 8;
/** Stops on each side of the current one that smooth the strategy (`neighbourShapes`). */
const NEIGHBOUR_RADIUS = 2;
const BEFORE_PREVIOUS = selectFrameNear(-2);
const PREVIOUS = selectFrameNear(-1);
const CURRENT = selectFrameNear(0);
const NEXT = selectFrameNear(1);
const AFTER_NEXT = selectFrameNear(2);

export function GraphVisualizer() {
  // Only the five-stop window: streamed batches past it never re-render the graph.
  const beforePrevious = useTrace(BEFORE_PREVIOUS);
  const previous = useTrace(PREVIOUS);
  const current = useTrace(CURRENT);
  const next = useTrace(NEXT);
  const afterNext = useTrace(AFTER_NEXT);
  const [requested, setRequested] = useState<ViewMode | null>(null);
  const [layoutMode, setLayoutMode] = useState<LayoutMode>("auto");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const toolbarRef = useRef<HTMLDivElement | null>(null);
  const legendRef = useRef<HTMLDivElement | null>(null);

  const frame = current ?? null;
  const nearby = useMemo(() => [beforePrevious, previous, current, next, afterNext], [beforePrevious, previous, current, next, afterNext]);

  const graph = useMemo(() => {
    const history = [previous, beforePrevious].filter((f) => f !== undefined).slice(0, GRACE_FRAMES);
    return buildViewGraph({ frame, history, requested });
  }, [frame, previous, beforePrevious, requested]);
  const topology = useMemo(() => detectTopology(graph.nodes, graph.edges, { forest: graph.isForest }), [graph]);
  const neighbours = useMemo(() => neighbourShapes(nearby, NEIGHBOUR_RADIUS, graph.view, requested, layoutMode), [nearby, graph.view, requested, layoutMode]);
  const strategy = useMemo(() => {
    const own = chooseStrategy(graph.view, topology, layoutMode);
    return layoutMode === "auto" ? smoothStrategy(own, neighbours.map((s) => s.strategy)) : own;
  }, [graph.view, topology, layoutMode, neighbours]);
  // The chip follows the same vote, so a one-stop ambiguity never flips its label.
  const topologyLabel = useMemo(() => (topology.kind === "empty" ? "empty" : majority(topology.kind, neighbours.map((s) => s.kind))), [topology.kind, neighbours]);
  const layoutKey = useMemo(() => `${structureKey(graph)}|${strategy}`, [graph, strategy]);

  const insets = useCallback((): Insets => {
    const toolbar = toolbarRef.current;
    const top = toolbar ? toolbar.offsetTop + toolbar.offsetHeight : 0;
    // The legend floats over the bottom corner (hidden on narrow screens): frame above it.
    const legend = legendRef.current;
    const canvas = legend?.offsetParent;
    const bottom = legend && canvas instanceof HTMLElement && legend.offsetHeight > 0 ? canvas.clientHeight - legend.offsetTop + LEGEND_CLEARANCE : 0;
    return { top: top + BADGE_ALLOWANCE, right: 0, bottom, left: 0 };
  }, []);

  const { containerRef, anchors, relayout, zoom } = useGraphCanvas({ graph, topology, strategy, layoutMode, layoutKey, selectedId, onSelect: setSelectedId, insets });
  const selected = graph.nodes.find((n) => n.id === selectedId) ?? null;

  return (
    <div className="relative min-h-0 flex-1 select-none overflow-hidden bg-canvas">
      <GraphToolbar
        ref={toolbarRef}
        view={graph.view}
        canProject={logicalPayload(frame) !== null}
        onView={(view) => {
          setRequested(view);
          setSelectedId(null);
        }}
        topology={topologyLabel}
        layoutMode={layoutMode}
        onLayoutMode={(mode) => {
          if (mode === layoutMode) relayout();
          else setLayoutMode(mode);
        }}
        onRelayout={relayout}
        onZoom={zoom}
      />
      {/*
        Cytoscape injects an unlayered `position: relative` rule for its container, which
        beats Tailwind's layered `absolute`. The wrapper owns the positioning; the container
        only fills it with percentage sizes, which hold under any `position`.
      */}
      <div className="absolute inset-0">
        <div ref={containerRef} className="h-full w-full" data-testid="graph-canvas" />
      </div>
      <PointerBadges nodes={graph.nodes} anchors={anchors} />
      {graph.nodes.length === 0 && (
        <div className="pointer-events-none absolute inset-0">
          <EmptyState icon={<Share2 className="size-10" strokeWidth={1.5} />} title="No heap structs or forest topology in scope">
            Step through code that allocates and links C structs, or that builds a parent-index forest, to see memory cards and hierarchies.
          </EmptyState>
        </div>
      )}
      {selected && (
        <NodeInspector
          node={selected}
          graph={graph}
          onSelect={setSelectedId}
          onClose={() => {
            setSelectedId(null);
          }}
        />
      )}
      {graph.nodes.length > 0 && <GraphLegend ref={legendRef} view={graph.view} />}
    </div>
  );
}
