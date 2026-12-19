/** Sort state of one cost table. */
import { useState } from "react";
import type { SortDir, SortKey } from "./profileModel";

export interface SortState {
  key: SortKey;
  dir: SortDir;
}

/**
 * `sort`, or *Self* in the same direction when it names a column the table no longer
 * shows: a miss column the active metric made redundant (*Self* holds the same values),
 * or a call-graph column hidden because Callgrind cannot tell calls from branches.
 */
export function fallbackSort(sort: SortState, columns: { l1: boolean; ll: boolean; callGraph: boolean }): SortState {
  const hidden =
    (sort.key === "l1Misses" && !columns.l1) ||
    (sort.key === "llMisses" && !columns.ll) ||
    (!columns.callGraph && (sort.key === "calls" || sort.key === "perCall" || sort.key === "inclusive"));
  return hidden ? { key: "self", dir: sort.dir } : sort;
}

/** Sort state of one table: a header click sorts by its column, a second click flips the order. */
export function useSort(initial: SortState): [SortState, (key: SortKey) => void] {
  const [sort, setSort] = useState(initial);
  const toggle = (key: SortKey) => {
    setSort((current) => (current.key === key ? { key, dir: current.dir === "asc" ? "desc" : "asc" } : { key, dir: key === "name" ? "asc" : "desc" }));
  };
  return [sort, toggle];
}
