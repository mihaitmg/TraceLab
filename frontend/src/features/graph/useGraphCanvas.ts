/**
 * Owns the Cytoscape instance for one visualizer: creates it once, reconciles every
 * new `ViewGraph` in place, re-runs the layout (positions and skip-edge bends) only when
 * the drawn structure, the strategy or the layout mode changes, remembers dragged nodes,
 * frames the camera after every layout, container resize and (until the user moves the
 * camera) step, and publishes screen anchors for the HTML badge overlay (throttled to
 * one update per frame).
 *
 * The visualizer is mounted only while its tab is active, so activating the tab
 * creates a fresh canvas that is laid out and framed like a first render.
 */
import cytoscape, { type Core } from "cytoscape";
import { useCallback, useEffect, useRef, useState } from "react";
import { GRAPH_STYLESHEET } from "./cyStyles";
import { MAX_ZOOM, MIN_ZOOM, NO_INSETS, ZOOM_STEP, badgeAnchors, fitCamera, reconcile, runLayout, zoomBy, type Insets, type LayoutHandle, type LayoutRun } from "./cyRenderer";
import { NO_BENDS, type Bends } from "./edgeBends";
import type { ViewGraph, ViewMode } from "./graphModel";
import { planLayout } from "./layoutPlan";
import type { LayoutMode, Point, Strategy } from "./layouts";
import type { Topology } from "./topology";

export interface GraphCanvasInput {
  graph: ViewGraph;
  topology: Topology;
  strategy: Strategy;
  layoutMode: LayoutMode;
  /** Changes exactly when a re-layout is due (`structureKey` + strategy). */
  layoutKey: string;
  /** Node shown in the inspector: kept selected on the canvas across steps. */
  selectedId?: string | null;
  onSelect: (id: string | null) => void;
  /** Canvas area covered by overlays, read each time the camera is framed. */
  insets?: () => Insets;
}

export function useGraphCanvas({ graph, topology, strategy, layoutMode, layoutKey, selectedId = null, onSelect, insets }: GraphCanvasInput) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const cyRef = useRef<Core | null>(null);
  const pinned = useRef(new Map<string, Point>());
  /** Edge bends of the last layout, re-applied to every step's edges until the next one. */
  const bends = useRef<Bends>(NO_BENDS);
  const applied = useRef<{ key: string; view: ViewMode | null; mode: LayoutMode | null }>({ key: "", view: null, mode: null });
  /** The layout in flight: stopped before the next one starts, so animations never overlap. */
  const layout = useRef<LayoutHandle | null>(null);
  const scheduleSync = useRef<() => void>(() => undefined);
  const scheduleFrame = useRef<() => void>(() => undefined);
  /** The user panned or zoomed since the last automatic framing: resizes keep their view. */
  const userCamera = useRef(false);
  const onSelectRef = useRef(onSelect);
  const insetsRef = useRef(insets);
  const [anchors, setAnchors] = useState<ReadonlyMap<string, Point>>(new Map());

  useEffect(() => {
    onSelectRef.current = onSelect;
    insetsRef.current = insets;
  }, [onSelect, insets]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    const cy = cytoscape({
      container,
      style: GRAPH_STYLESHEET,
      minZoom: MIN_ZOOM,
      maxZoom: MAX_ZOOM,
      userPanningEnabled: true,
      userZoomingEnabled: true,
      boxSelectionEnabled: false,
      autoungrabify: false,
      selectionType: "single",
    });
    let syncFrame = 0;
    let cameraFrame = 0;
    let pressed = false;

    const sync = () => {
      if (syncFrame !== 0) return;
      syncFrame = requestAnimationFrame(() => {
        syncFrame = 0;
        setAnchors(badgeAnchors(cy));
      });
    };
    // Measure and fit on the next frame, once the browser has settled the container size.
    const frame = () => {
      cancelAnimationFrame(cameraFrame);
      cameraFrame = requestAnimationFrame(() => {
        cameraFrame = 0;
        cy.resize();
        if (fitCamera(cy, insetsRef.current?.() ?? NO_INSETS)) userCamera.current = false;
        sync();
      });
    };
    scheduleSync.current = sync;
    scheduleFrame.current = frame;

    cy.on("pan zoom resize position add remove data layoutstop", sync);
    cy.on("tapstart", () => {
      pressed = true;
    });
    cy.on("tapend", () => {
      pressed = false;
    });
    cy.on("viewport", () => {
      if (pressed) userCamera.current = true;
    });
    const onWheel = () => {
      userCamera.current = true;
    };
    container.addEventListener("wheel", onWheel, { passive: true });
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
    const observer =
      typeof ResizeObserver === "undefined"
        ? null
        : new ResizeObserver(() => {
            if (userCamera.current) {
              cy.resize();
              sync();
            } else {
              frame();
            }
          });
    observer?.observe(container);
    cyRef.current = cy;
    // A fresh canvas has nothing laid out yet (StrictMode remounts reuse the refs).
    applied.current = { key: "", view: null, mode: null };
    pinned.current.clear();
    userCamera.current = false;
    return () => {
      layout.current?.stop();
      layout.current = null;
      observer?.disconnect();
      container.removeEventListener("wheel", onWheel);
      cancelAnimationFrame(syncFrame);
      cancelAnimationFrame(cameraFrame);
      scheduleSync.current = () => undefined;
      scheduleFrame.current = () => undefined;
      cy.destroy();
      cyRef.current = null;
    };
  }, []);

  /** Supersede the layout in flight, then frame the camera once the new one settles. */
  const startLayout = useCallback((cy: Core, run: Omit<LayoutRun, "onDone">) => {
    layout.current?.stop();
    layout.current = runLayout(cy, { ...run, onDone: () => { scheduleFrame.current(); } });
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
    const plan = structural ? planLayout(graph, topology, strategy, layoutMode) : null;
    if (plan) bends.current = plan.bends;
    const hadNodes = cy.nodes().nonempty();
    reconcile(cy, graph, (id) => plan?.positions.get(id), bends.current);
    if (plan) {
      state.key = layoutKey;
      startLayout(cy, { strategy, positions: plan.positions, packed: plan.packed, pinned: pinned.current, animate: hadNodes });
    } else if (!userCamera.current) {
      // Auto-fit stays on until the user pans or zooms: keep the step framed.
      scheduleFrame.current();
    }
    scheduleSync.current();
  }, [graph, topology, strategy, layoutMode, layoutKey, startLayout]);

  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.batch(() => {
      cy.nodes(":selected").forEach((node) => {
        if (node.id() !== selectedId) node.unselect();
      });
      if (selectedId !== null) cy.getElementById(selectedId).select();
    });
  }, [selectedId, graph]);

  /** Re-Layout / Center: forget dragged positions, lay everything out afresh and frame it. */
  const relayout = useCallback(() => {
    const cy = cyRef.current;
    if (!cy) return;
    pinned.current.clear();
    const plan = planLayout(graph, topology, strategy, layoutMode);
    bends.current = plan.bends;
    reconcile(cy, graph, (id) => plan.positions.get(id), bends.current);
    startLayout(cy, { strategy, positions: plan.positions, packed: plan.packed, pinned: pinned.current, animate: true });
  }, [graph, strategy, topology, layoutMode, startLayout]);

  const zoom = useCallback((direction: "in" | "out") => {
    const cy = cyRef.current;
    if (!cy) return;
    userCamera.current = true;
    zoomBy(cy, direction === "in" ? ZOOM_STEP : 1 / ZOOM_STEP);
  }, []);

  return { containerRef, anchors, relayout, zoom };
}
