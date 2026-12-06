/**
 * Cytoscape stylesheet. Node visuals are SVG images (`nodeSvg.ts`); this sheet sizes
 * them, adds state overlays, and styles edges by role: field links, layered skip edges,
 * root self-loops, the active traversal edge, dangling references (live → freed) and
 * links stored in freed blocks.
 */
import type cytoscape from "cytoscape";
import { VERTEX_SIZE } from "./nodeSvg";

const EDGE_BASE = {
  width: 2.2,
  "line-color": "#38bdf8",
  "target-arrow-color": "#38bdf8",
  "target-arrow-shape": "triangle",
  "arrow-scale": 1.3,
  "curve-style": "bezier",
  "control-point-step-size": 45,
  // Arrowheads stop proud of the node boundary instead of disappearing under it.
  "target-distance-from-node": 3,
  "source-distance-from-node": 3,
  label: "",
  "z-index": 10,
} as const;

export const GRAPH_STYLESHEET = [
  {
    selector: "node",
    style: {
      shape: "round-rectangle",
      width: "data(width)",
      height: "data(height)",
      "background-opacity": 0,
      "background-image": "data(image)",
      "background-fit": "contain",
      "background-clip": "none",
      "border-width": 0,
      "z-index": 5,
      "transition-property": "opacity",
      "transition-duration": 180,
    },
  },
  { selector: "node[?vertex]", style: { shape: "ellipse", width: VERTEX_SIZE, height: VERTEX_SIZE } },
  { selector: "node[?retained]", style: { opacity: 0.45 } },
  { selector: "node[?released]", style: { opacity: 0.85 } },
  { selector: "node[?leaving]", style: { opacity: 0.15 } },
  { selector: "node:selected", style: { "overlay-color": "#f59e0b", "overlay-padding": 6, "overlay-opacity": 0.2 } },
  { selector: "edge", style: EDGE_BASE },
  {
    selector: 'edge[label != ""]',
    style: {
      label: "data(label)",
      "edge-text-rotation": "autorotate",
      // Staggered per edge (`labelOffset`) so labels on crossing chords do not collide.
      "text-margin-x": "data(labelX)",
      "text-margin-y": "data(labelY)",
      "font-family": "JetBrains Mono, ui-monospace, monospace",
      "font-size": 10,
      "font-weight": "bold",
      color: "#f8fafc",
      "text-background-color": "#0f172a",
      "text-background-opacity": 1,
      "text-background-padding": "3px",
      "text-background-shape": "roundrectangle",
      "text-border-width": 1,
      "text-border-color": "#334155",
      "text-border-opacity": 1,
    },
  },
  { selector: 'edge[?logical][label != ""]', style: { color: "#fde047" } },
  {
    // A layered skip edge (`edgeBends.ts`): one control point pushed aside so the arc clears
    // the nodes of the ranks it skips. Its label rides the arc, away from other chords, so
    // it drops the crossing stagger.
    selector: "edge[?bend]",
    style: {
      "curve-style": "unbundled-bezier",
      "control-point-distances": "data(bend)",
      "control-point-weights": 0.5,
      "text-margin-x": 0,
      "text-margin-y": 0,
    },
  },
  {
    // A root's self-parent edge (`n->parent = n`, `parent[i] == i`): a loop above the node
    // with its field label upright at the apex instead of a staggered chord label.
    selector: "edge[?loop]",
    style: {
      "curve-style": "bezier",
      "loop-direction": "0deg",
      "loop-sweep": "-40deg",
      "control-point-step-size": 56,
      "edge-text-rotation": "none",
      "text-margin-x": 0,
      "text-margin-y": -6,
    },
  },
  { selector: "edge[?fromReleased]", style: { "line-color": "#7f1d1d", "target-arrow-color": "#7f1d1d", "line-style": "dashed", opacity: 0.7 } },
  { selector: "edge[?intoReleased]", style: { width: 2.8, "line-color": "#ef4444", "target-arrow-color": "#ef4444", "line-style": "dashed" } },
  { selector: "edge[?retained]", style: { "line-style": "dashed", opacity: 0.4 } },
  { selector: "edge[?active]", style: { width: 3.6, "line-color": "#f59e0b", "target-arrow-color": "#f59e0b", "z-index": 99 } },
  {
    // The active edge's label with its bound local (`weight: 3 (weight = 3)`): too long to
    // run along an edge between two ranks, so it stays upright.
    selector: "edge[?metric]",
    style: {
      "edge-text-rotation": "none",
      color: "#fef3c7",
      "text-background-color": "#b45309",
      "text-background-padding": "4px",
      "text-border-color": "#f59e0b",
      "text-border-width": 1.5,
    },
  },
] as unknown as cytoscape.StylesheetJson;
