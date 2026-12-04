/**
 * Owns the Cytoscape instance for one visualizer: creates it once, reconciles every
 * new `ViewGraph` in place, re-runs the layout only when the drawn structure, the
 * strategy or the layout mode changes, remembers dragged nodes, and publishes
 * screen anchors for the HTML badge overlay (throttled to one update per frame).
 */
import cytoscape, { type Core } from "cytoscape";
import { useCallback, useEffect, useRef, useState } from "react";
import { GRAPH_STYLESHEET } from "./cyStyles";
import { MIN_ZOOM, badgeAnchors, reconcile, runLayout } from "./cyRenderer";
import { layoutInput, type ViewGraph, type ViewMode } from "./graphModel";
import { computePositions, type LayoutMode, type Point, type Strategy } from "./layouts";
import type { Topology } from "./topology";

export interface GraphCanvasInput {
  graph: ViewGraph;
  topology: Topology;
  strategy: Strategy;
  layoutMode: LayoutMode;
  /** Changes exactly when a re-layout is due (`structureKey` + strategy). */
  layoutKey: string;
  onSelect: (id: string | null) => void;
}

export function useGraphCanvas({ graph, topology, strategy, layoutMode, layoutKey, onSelect }: GraphCanvasInput) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const cyRef = useRef<Core | null>(null);
  const pinned = useRef(new Map<string, Point>());
  const applied = useRef<{ key: string; view: ViewMode | null; mode: LayoutMode | null }>({ key: "", view: null, mode: null });
  const scheduleSync = useRef<() => void>(() => undefined);
  const onSelectRef = useRef(onSelect);
  const [anchors, setAnchors] = useState<ReadonlyMap<string, Point>>(new Map());

  useEffect(() => {
    onSelectRef.current = onSelect;
  }, [onSelect]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    const cy = cytoscape({ container, style: GRAPH_STYLESHEET, minZoom: MIN_ZOOM, maxZoom: 2.5, boxSelectionEnabled: false });
    let frame = 0;
    const sync = () => {
      if (frame !== 0) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        setAnchors(badgeAnchors(cy));
      });
    };
    scheduleSync.current = sync;
    cy.on("pan zoom resize position add remove data layoutstop", sync);
    cy.on("dragfree", "node", (event) => {
      const node = event.target as cytoscape.NodeSingular;
      pinned.current.set(node.id(), { ...node.position() });
    });
    cy.on("tap", "node", (event) => {
      onSelectRef.current((event.target as cytoscape.NodeSingular).id());
    });
    cy.on("tap", (event) => {
      if (event.target === cy) onSelectRef.current(null);
    });
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(() => {
      cy.resize();
      sync();
    });
    observer?.observe(container);
    cyRef.current = cy;
    // A fresh canvas has nothing laid out yet (StrictMode remounts reuse the refs).
    applied.current = { key: "", view: null, mode: null };
    pinned.current.clear();
    return () => {
      observer?.disconnect();
      cancelAnimationFrame(frame);
      scheduleSync.current = () => undefined;
      cy.destroy();
      cyRef.current = null;
    };
  }, []);

  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    const state = applied.current;
    if (state.view !== graph.view) {
      // A different view is a different picture: start from a clean canvas.
      cy.elements().remove();
      pinned.current.clear();
      state.key = "";
      state.view = graph.view;
    }
    if (state.mode !== layoutMode) {
      pinned.current.clear();
      state.mode = layoutMode;
      state.key = "";
    }
    const structural = layoutKey !== state.key;
    const { nodes, edges } = layoutInput(graph);
    const positions = structural ? computePositions(strategy, nodes, edges, topology) : null;
    const hadNodes = cy.nodes().nonempty();
    reconcile(cy, graph, (id) => positions?.get(id));
    if (positions) {
      state.key = layoutKey;
      runLayout(cy, { strategy, positions, pinned: pinned.current, animate: hadNodes });
    }
    scheduleSync.current();
  }, [graph, topology, strategy, layoutMode, layoutKey]);

  /** Re-Layout / Center: forget dragged positions and lay everything out afresh. */
  const relayout = useCallback(() => {
    const cy = cyRef.current;
    if (!cy) return;
    pinned.current.clear();
    const { nodes, edges } = layoutInput(graph);
    runLayout(cy, { strategy, positions: computePositions(strategy, nodes, edges, topology), pinned: pinned.current, animate: true });
  }, [graph, strategy, topology]);

  return { containerRef, anchors, relayout };
}
