/** Display strings for graph overlays (badges and the details pill). */
import type { Release, ViewNode } from "./graphModel";

/** `[FREED]`, `[FREED · DANGLING]`, `[TCACHE]` … or `null` for live blocks. */
export function releaseTag(release: Release, dangling: boolean): string | null {
  if (release === null) return null;
  const base = release === "tcache" ? "TCACHE" : "FREED";
  return dangling ? `[${base} · DANGLING]` : `[${base}]`;
}

/** Traversal tags from the backend already end in an arrow (`e→`); names get `↓`. */
export function pointerText(name: string): string {
  return name.endsWith("→") ? name : `${name} ↓`;
}

export function statusText(node: Pick<ViewNode, "release" | "retained" | "raw">): string {
  if (node.release === "tcache") return "Released: glibc tcache metadata found in its bytes";
  if (node.release === "free") return node.raw.freed_by ? `Freed by free(${node.raw.freed_by})` : "Freed";
  if (node.retained) return "Out of scope for this stop (kept for a short grace window)";
  return "";
}
