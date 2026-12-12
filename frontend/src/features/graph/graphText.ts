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

/** Approximate px per character of the badge font (11px extra-bold monospace). */
const BADGE_CHAR = 7;
/** Horizontal padding, border and icon of one badge. */
const BADGE_CHROME = 20;
const BADGE_SPACING = 4;

/** Estimated width of a node's badge overlay (its widest row), for layout spacing. */
export function badgeWidth(node: Pick<ViewNode, "pointers" | "release" | "dangling">): number {
  const pointers = node.pointers.reduce((sum, name, i) => sum + pointerText(name).length * BADGE_CHAR + BADGE_CHROME + (i > 0 ? BADGE_SPACING : 0), 0);
  const tag = releaseTag(node.release, node.dangling);
  return Math.max(pointers, tag === null ? 0 : tag.length * BADGE_CHAR + BADGE_CHROME + 12);
}

export function statusText(node: Pick<ViewNode, "release" | "retained" | "raw">): string {
  if (node.release === "tcache") return "Released: glibc tcache metadata found in its bytes";
  if (node.release === "free") return node.raw.freed_by ? `Freed by free(${node.raw.freed_by})` : "Freed";
  if (node.retained) return "Out of scope for this stop (kept for a short grace window)";
  return "";
}
