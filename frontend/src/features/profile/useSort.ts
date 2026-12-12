/** Sort state of one cost table. */
import { useState } from "react";
import type { SortDir, SortKey } from "./profileModel";

export interface SortState {
  key: SortKey;
  dir: SortDir;
}

/** Sort state of one table: a header click sorts by its column, a second click flips the order. */
export function useSort(initial: SortState): [SortState, (key: SortKey) => void] {
  const [sort, setSort] = useState(initial);
  const toggle = (key: SortKey) => {
    setSort((current) => (current.key === key ? { key, dir: current.dir === "asc" ? "desc" : "asc" } : { key, dir: key === "name" ? "asc" : "desc" }));
  };
  return [sort, toggle];
}
