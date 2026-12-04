/**
 * Pointer & logical graph visualizer: the backend's logical projection (`G = (V, E)`)
 * or the physical heap mesh, laid out by detected topology (or a manual override) and
 * reconciled in place between steps.
 */
import { Share2 } from "lucide-react";
import { useMemo, useState } from "react";
import { EmptyState } from "../../components/EmptyState";
import { useTrace } from "../../session/traceStore";
import { GraphLegend } from "./GraphLegend";
import { GraphToolbar } from "./GraphToolbar";
import { GRACE_FRAMES, buildViewGraph, logicalPayload, neighbourShapes, structureKey, type ViewMode } from "./graphModel";
import { chooseStrategy, majority, smoothStrategy, type LayoutMode } from "./layouts";
import { NodeDetails } from "./NodeDetails";
import { PointerBadges } from "./PointerBadges";
import { detectTopology } from "./topology";
import { useGraphCanvas } from "./useGraphCanvas";

export function GraphVisualizer() {
  const frames = useTrace((s) => s.frames);
  const cursor = useTrace((s) => s.cursor);
  const [requested, setRequested] = useState<ViewMode | null>(null);
  const [layoutMode, setLayoutMode] = useState<LayoutMode>("auto");
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const index = Math.min(Math.max(0, cursor), frames.length - 1);
  const frame = frames[index] ?? null;
  const previous = frames[index - 1];
  const beforePrevious = frames[index - 2];

  const graph = useMemo(() => {
    const history = [previous, beforePrevious].filter((f) => f !== undefined).slice(0, GRACE_FRAMES);
    return buildViewGraph({ frame, history, requested });
  }, [frame, previous, beforePrevious, requested]);
  const topology = useMemo(() => detectTopology(graph.nodes, graph.edges, { forest: graph.isForest }), [graph]);
  const neighbours = useMemo(() => neighbourShapes(frames, index, graph.view, requested, layoutMode), [frames, index, graph.view, requested, layoutMode]);
  const strategy = useMemo(() => {
    const own = chooseStrategy(graph.view, topology, layoutMode);
    return layoutMode === "auto" ? smoothStrategy(own, neighbours.map((s) => s.strategy)) : own;
  }, [graph.view, topology, layoutMode, neighbours]);
  // The chip follows the same vote, so a one-stop ambiguity never flips its label.
  const topologyLabel = useMemo(() => (topology.kind === "empty" ? "empty" : majority(topology.kind, neighbours.map((s) => s.kind))), [topology.kind, neighbours]);
  const layoutKey = useMemo(() => `${structureKey(graph)}|${strategy}`, [graph, strategy]);

  const { containerRef, anchors, relayout } = useGraphCanvas({ graph, topology, strategy, layoutMode, layoutKey, onSelect: setSelectedId });
  const selected = graph.nodes.find((n) => n.id === selectedId) ?? null;

  return (
    <div className="relative h-full select-none overflow-hidden bg-canvas">
      <GraphToolbar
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
      />
      <div ref={containerRef} className="absolute inset-0" data-testid="graph-canvas" />
      <PointerBadges nodes={graph.nodes} anchors={anchors} />
      {graph.nodes.length === 0 && (
        <div className="pointer-events-none absolute inset-0">
          <EmptyState icon={<Share2 className="size-10" strokeWidth={1.5} />} title="No heap structs or forest topology in scope">
            Step through code that allocates and links C structs, or that builds a parent-index forest, to see memory cards and hierarchies.
          </EmptyState>
        </div>
      )}
      {selected && (
        <NodeDetails
          node={selected}
          onClose={() => {
            setSelectedId(null);
          }}
        />
      )}
      {graph.nodes.length > 0 && <GraphLegend view={graph.view} />}
    </div>
  );
}
