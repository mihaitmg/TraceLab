/** `audit` and `profile` are only ever chosen by the user: no frame calls for them. */
export type VisualizerTab = "arrays" | "graph" | "audit" | "profile";

/** The tab a frame clearly calls for, or `null` when it holds both kinds of data. */
export function suggestTab(arrayCount: number, graphCount: number): VisualizerTab | null {
  if (graphCount > 0 && arrayCount === 0) return "graph";
  if (arrayCount > 0 && graphCount === 0) return "arrays";
  return null;
}
