/**
 * Curated C programs. Each one is traced end to end by the real backend engine before
 * it ships (see docs/PROGRESS.md), so every preset completes and exercises a visualizer.
 *
 * Every `c/<stem>.c` is also recorded for the static demo (`make demo-recordings`) as
 * `public/recordings/<id>.tracelab.json`, where the id is the stem with `-` for `_`. A
 * preset with `stdin` keeps it in a sibling `c/<stem>.stdin` file for the generator.
 */
import { IS_DEMO_MODE } from "../lib/demoMode";
import avlRotations from "./c/avl_rotations.c?raw";
import binarySearch from "./c/binary_search.c?raw";
import circularList from "./c/circular_list.c?raw";
import dijkstra from "./c/dijkstra.c?raw";
import doublyList from "./c/doubly_list.c?raw";
import dsuNodeTable from "./c/dsu_node_table.c?raw";
import dsuParentArray from "./c/dsu_parent_array.c?raw";
import leakAndUaf from "./c/leak_and_uaf.c?raw";
import matrixMinPath from "./c/matrix_min_path.c?raw";
import pointerMatrix from "./c/pointer_matrix.c?raw";
import quicksort from "./c/quicksort.c?raw";
import showcaseDemo from "./c/showcase_demo.c?raw";

export type PresetCategory = "Showcase" | "Trees & graphs" | "Arrays & matrices" | "Lists & memory";

export interface Preset {
  id: string;
  title: string;
  category: PresetCategory;
  summary: string;
  code: string;
  stdin?: string;
}

export const PRESETS: readonly Preset[] = [
  {
    id: "showcase-demo",
    title: "Full showcase (graph, heap, DP)",
    category: "Showcase",
    summary: "Heap adjacency lists, a BFS over freed queue nodes, a DP matrix, recursion and full cleanup.",
    code: showcaseDemo,
  },
  {
    id: "avl-rotations",
    title: "AVL tree rotations",
    category: "Trees & graphs",
    summary: "Recursive inserts with left, right and double rotations, then free_tree().",
    code: avlRotations,
  },
  {
    id: "dijkstra",
    title: "Dijkstra shortest paths",
    category: "Trees & graphs",
    summary: "Adjacency lists projected as a weighted graph with live edge relaxation.",
    code: dijkstra,
  },
  {
    id: "dsu-parent-array",
    title: "Union-find (parent array)",
    category: "Trees & graphs",
    summary: "A self-indexed int parent[] buffer rendered as a forest, with path halving.",
    code: dsuParentArray,
  },
  {
    id: "dsu-node-table",
    title: "Union-find (node table)",
    category: "Trees & graphs",
    summary: "Heap UFNode structs reached through a UFNode ** table, joined by rank.",
    code: dsuNodeTable,
  },
  {
    id: "quicksort",
    title: "Quicksort (Lomuto)",
    category: "Arrays & matrices",
    summary: "Partitioning with i/j cursors; the pivot is traced back to its source slot.",
    code: quicksort,
  },
  {
    id: "binary-search",
    title: "Binary search",
    category: "Arrays & matrices",
    summary: "low, mid and high cursors converging on a target and on a miss.",
    code: binarySearch,
  },
  {
    id: "matrix-min-path",
    title: "Matrix DP (min path sum)",
    category: "Arrays & matrices",
    summary: "dp[i][j] filled from ∞ sentinels with row/column access highlights.",
    code: matrixMinPath,
  },
  {
    id: "pointer-matrix",
    title: "int ** pointer matrix",
    category: "Arrays & matrices",
    summary: "A heap matrix built from row pointers, filled, read and freed row by row.",
    code: pointerMatrix,
  },
  {
    id: "doubly-list",
    title: "Doubly linked list",
    category: "Lists & memory",
    summary: "push_back with prev/next links, then a backwards walk.",
    code: doublyList,
  },
  {
    id: "circular-list",
    title: "Circular linked list",
    category: "Lists & memory",
    summary: "The tail links back to the head; the ring layout keeps traversal order.",
    code: circularList,
  },
  {
    id: "leak-and-uaf",
    title: "Leak & use-after-free",
    category: "Lists & memory",
    summary: "A dangling pointer reads a freed block, then the last reference to another is lost.",
    code: leakAndUaf,
  },
];

export const DEFAULT_PRESET_ID = "quicksort";
/** The static demo opens on the program that exercises every visualizer. */
export const DEMO_DEFAULT_PRESET_ID = "showcase-demo";

export function defaultPresetId(demo: boolean = IS_DEMO_MODE): string {
  return demo ? DEMO_DEFAULT_PRESET_ID : DEFAULT_PRESET_ID;
}

export function findPreset(id: string): Preset | undefined {
  return PRESETS.find((p) => p.id === id);
}

export function defaultPreset(): Preset {
  const preset = findPreset(defaultPresetId()) ?? PRESETS[0];
  if (!preset) throw new Error("No presets are bundled.");
  return preset;
}
