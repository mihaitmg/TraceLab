import { describe, expect, it } from "vitest";
import type { ArraySnapshot, ExecutionSnapshot, GraphNode } from "../../api/contracts";
import { snapshot, withoutCallerFields } from "../../test/builders";
import recorded from "../../test/fixtures/arraySnapshots.json";
import {
  INFINITY,
  barHeight,
  cellKey,
  changedCells,
  changedSlots,
  cursorLayout,
  defaultLayout,
  elementTypeLabel,
  findPrevious,
  groupArraysByFrame,
  isInfinity,
  isMatrix,
  isPointerMatrix,
  matrixFocus,
  matrixGeometry,
  maxMagnitude,
  originSlots,
  ownerNode,
  toCell,
} from "./arrayModel";

/** Snapshots recorded from real `TraceEngine` runs over the presets. */
const frames = recorded as unknown as Record<string, ExecutionSnapshot>;

function frame(name: string): ExecutionSnapshot {
  const found = frames[name];
  if (!found) throw new Error(`missing fixture ${name}`);
  return found;
}

function arrayOf(name: string, arrayName: string): ArraySnapshot {
  const found = frame(name).arrays.find((a) => a.name === arrayName);
  if (!found) throw new Error(`missing array ${arrayName} in ${name}`);
  return found;
}

function array(overrides: Partial<ArraySnapshot> = {}): ArraySnapshot {
  return {
    name: "values",
    type: "int[4]",
    kind: "array",
    element_type: "int",
    is_compound: false,
    capacity: 4,
    elements: [1, 2, 3, 4],
    dimensions: null,
    rows: null,
    access: null,
    active_indices: {},
    frame_depth: 0,
    ...overrides,
  };
}

function heapNode(overrides: Partial<GraphNode> = {}): GraphNode {
  return {
    id: "0x4052a0",
    type: "struct",
    c_type: "struct Stack",
    label: "Stack",
    status: "active",
    fields: {},
    is_active: true,
    is_freed: false,
    is_dangling: false,
    pointers: [],
    self_ref_order: [],
    freed_via: null,
    freed_by: null,
    allocation: null,
    leak: null,
    ...overrides,
  };
}

describe("toCell", () => {
  it("reads numbers and numeric strings as metrics", () => {
    expect(toCell(42)).toEqual({ text: "42", metric: 42, isInfinity: false, fields: null });
    expect(toCell("-3.5")).toMatchObject({ metric: -3.5 });
    expect(toCell("1e3")).toMatchObject({ metric: 1000 });
  });

  it("gives non-numeric values no metric", () => {
    expect(toCell("97 'a'")).toMatchObject({ text: "97 'a'", metric: null });
    expect(toCell("0x405010")).toMatchObject({ metric: null });
  });

  it("flags the backend's infinity sentinel in both signs", () => {
    expect(toCell(INFINITY)).toMatchObject({ isInfinity: true, metric: null });
    expect(isInfinity(`-${INFINITY}`)).toBe(true);
    expect(isInfinity("inf")).toBe(false);
  });

  it("keeps struct fields in declaration order and prefers the backend label", () => {
    const cell = toCell({ fields: { to: 3, weight: 7 }, label: "→3 (7)", value: 7, secondary: "", address: null });
    expect(cell.fields).toEqual([["to", 3], ["weight", 7]]);
    expect(cell.text).toBe("→3 (7)");
    expect(cell.metric).toBe(7);
  });

  it("builds a label from the fields when the backend sent none", () => {
    const cell = toCell({ fields: { id: 1, name: '"ab,c"' }, label: "", value: "x", secondary: "", address: null });
    expect(cell.text).toBe('id: 1, name: "ab,c"');
    expect(cell.metric).toBeNull();
  });
});

describe("bar heights", () => {
  it("scales against the largest magnitude, negatives included", () => {
    const cells = [5, -20, 10].map(toCell);
    const max = maxMagnitude(cells);
    expect(max).toBe(20);
    expect(cells.map((c) => barHeight(c, max))).toEqual([25, 100, 50]);
  });

  it("never draws an invisible bar and fills infinity", () => {
    const cells = [0, 1000, INFINITY, "text"].map(toCell);
    const max = maxMagnitude(cells);
    expect(barHeight(cells[0]!, max)).toBe(6);
    expect(barHeight(cells[2]!, max)).toBe(100);
    expect(barHeight(cells[3]!, max)).toBe(10);
  });

  it("avoids dividing by zero on all-zero or empty arrays", () => {
    expect(maxMagnitude([0, 0].map(toCell))).toBe(1);
    expect(maxMagnitude([])).toBe(1);
  });
});

describe("cursorLayout", () => {
  it("groups the backend's proven cursors by slot", () => {
    const sorted = arrayOf("binary_search_cursors", "sorted");
    const layout = cursorLayout(sorted, sorted.elements.length);
    expect(layout.cursors.map((c) => c.name).sort()).toEqual(["high", "low", "mid"]);
    expect(layout.bySlot.get(5)).toEqual(["mid"]);
    expect(layout.bySlot.get(0)).toEqual(["low"]);
    expect(layout.bySlot.get(11)).toEqual(["high"]);
  });

  it("stacks cursors that share a slot", () => {
    const layout = cursorLayout({ active_indices: { lo: 2, hi: 2 } }, 4);
    expect(layout.bySlot.get(2)).toEqual(["lo", "hi"]);
  });

  it("reports out-of-bounds cursors without placing them on a slot", () => {
    const layout = cursorLayout({ active_indices: { k: 4, m: -1, ok: 3 } }, 4);
    expect(layout.cursors.filter((c) => c.outOfBounds).map((c) => c.name)).toEqual(["k", "m"]);
    expect([...layout.bySlot.keys()]).toEqual([3]);
  });

  it("skips non-integer indices", () => {
    expect(cursorLayout({ active_indices: { f: 1.5 } }, 4).cursors).toEqual([]);
  });
});

describe("originSlots", () => {
  it("marks the slot a scalar local was loaded from, with its current value", () => {
    const f = frame("quicksort_pivot");
    const marks = originSlots("arr", 8, f);
    expect(marks.get(7)).toEqual([{ variable: "pivot", value: 19 }]);
    expect(marks.size).toBe(1);
  });

  it("ignores origins in other arrays and outside the array", () => {
    const f = snapshot(1, {
      value_origins: { a: { array: "other", index: 0 }, b: { array: "values", index: 9 }, c: { array: "values", index: 1 } },
      stack_frames: { locals: { c: 2 }, hazards: {}, callers: [] },
    });
    const marks = originSlots("values", 4, f);
    expect([...marks.keys()]).toEqual([1]);
    expect(marks.get(1)).toEqual([{ variable: "c", value: 2 }]);
  });
});

describe("diff detection", () => {
  it("finds the swapped slot between two recorded stops", () => {
    const before = frame("quicksort_swap_before");
    const after = frame("quicksort_swap_after");
    const current = arrayOf("quicksort_swap_after", "arr");
    const previous = findPrevious(current, before);
    expect(previous).not.toBeNull();
    expect([...changedSlots(current, previous)]).toEqual([0]);
    expect(changedSlots(current, findPrevious(current, after)).size).toBe(0);
  });

  it("does not diff against an array of a different shape or a missing frame", () => {
    const current = array();
    expect(findPrevious(current, null)).toBeNull();
    const reshaped = snapshot(0, { arrays: [array({ element_type: "double" })] });
    expect(findPrevious(current, reshaped)).toBeNull();
    expect(changedSlots(current, null).size).toBe(0);
  });

  it("diffs a recursive array against the same frame's previous copy", () => {
    // quick_sort(arr) calling itself: the caller's `arr` (depth 1) is listed before the callee's (depth 2).
    const caller = array({ name: "arr", frame_depth: 1, elements: [5, 1, 4, 2] });
    const before = snapshot(0, { arrays: [caller, array({ name: "arr", frame_depth: 2, elements: [1, 4, 2, 7] })] });
    const current = array({ name: "arr", frame_depth: 2, elements: [1, 2, 4, 7] });
    const previous = findPrevious(current, before);
    expect(previous?.frame_depth).toBe(2);
    expect([...changedSlots(current, previous)]).toEqual([1, 2]);
    expect(findPrevious(caller, before)?.frame_depth).toBe(1);
  });

  it("does not diff a new activation against its caller's array of the same name", () => {
    const before = snapshot(0, { arrays: [array({ name: "arr", frame_depth: 1 })] });
    expect(findPrevious(array({ name: "arr", frame_depth: 2 }), before)).toBeNull();
  });

  it("falls back to the name for snapshots without frame depths", () => {
    const before = withoutCallerFields(snapshot(0, { arrays: [array({ name: "arr", elements: [1, 2, 3, 4] })] }));
    const current = withoutCallerFields(snapshot(1, { arrays: [array({ name: "arr", elements: [1, 9, 3, 4] })] })).arrays[0]!;
    expect([...changedSlots(current, findPrevious(current, before))]).toEqual([1]);
    expect(findPrevious(array({ name: "arr", frame_depth: 2 }), before)).not.toBeNull();
  });

  it("only compares slots both stops hold", () => {
    const grown = array({ elements: [1, 9, 3, 4, 5] });
    expect([...changedSlots(grown, array())]).toEqual([1]);
  });

  it("compares struct elements by their fields", () => {
    const el = (w: number) => ({ fields: { w }, label: "", value: w, secondary: "", address: null });
    const prev = array({ is_compound: true, elements: [el(1), el(2)] });
    const next = array({ is_compound: true, elements: [el(1), el(5)] });
    expect([...changedSlots(next, prev)]).toEqual([1]);
  });

  it("finds the matrix cell a DP step wrote", () => {
    const current = arrayOf("matrix_access_after", "dp");
    const previous = findPrevious(current, frame("matrix_access_before"));
    expect([...changedCells(current, previous)]).toEqual([cellKey(1, 1)]);
    expect(changedCells(arrayOf("matrix_access_after", "cost"), arrayOf("matrix_access_before", "cost")).size).toBe(0);
    expect(changedCells(current, null).size).toBe(0);
  });
});

describe("matrix geometry and focus", () => {
  it("recognises matrices only when rows are present", () => {
    expect(isMatrix(arrayOf("matrix_access_before", "dp"))).toBe(true);
    expect(isMatrix(array({ kind: "matrix", rows: null }))).toBe(false);
    expect(isMatrix(array())).toBe(false);
  });

  it("takes dimensions from DWARF and falls back to the rows", () => {
    expect(matrixGeometry(arrayOf("matrix_access_before", "dp"))).toMatchObject({ rowCount: 4, colCount: 5 });
    const ragged = array({ kind: "matrix", rows: [[1], [2, 3, 4]], dimensions: null });
    expect(matrixGeometry(ragged)).toMatchObject({ rowCount: 2, colCount: 3 });
  });

  it("resolves the in-bounds [row][col] target of the current access", () => {
    const dp = arrayOf("matrix_access_before", "dp");
    const focus = matrixFocus(dp, matrixGeometry(dp));
    expect(focus.row).toEqual({ expression: "i", value: 1, inBounds: true });
    expect(focus.col).toEqual({ expression: "j", value: 1, inBounds: true });
    expect(focus.target).toEqual({ row: 1, col: 1 });
    expect(focus.description).toBe("dp[i][j] -> dp[1][1]");
  });

  it("keeps an out-of-bounds coordinate visible but drops the target cell", () => {
    const grid = arrayOf("pointer_matrix", "grid");
    const focus = matrixFocus(grid, matrixGeometry(grid));
    expect(focus.row).toEqual({ expression: "rows - 1", value: 2, inBounds: false });
    expect(focus.col?.inBounds).toBe(true);
    expect(focus.target).toBeNull();
  });

  it("has no focus without an access", () => {
    const m = array({ kind: "matrix", rows: [[1]], dimensions: [1, 1] });
    expect(matrixFocus(m, matrixGeometry(m))).toEqual({ row: null, col: null, target: null, description: null });
  });
});

describe("ownership", () => {
  it("recognises int** matrices by the pointer the local holds", () => {
    const f = frame("pointer_matrix");
    expect(isPointerMatrix(arrayOf("pointer_matrix", "grid"), f.stack_frames.locals)).toBe(true);
    const fixed = frame("matrix_access_before");
    expect(isPointerMatrix(arrayOf("matrix_access_before", "dp"), fixed.stack_frames.locals)).toBe(false);
    expect(isPointerMatrix(array(), { values: "0x405010" })).toBe(false);
  });

  it("finds the live heap struct that owns a struct-reached buffer", () => {
    const owner = heapNode({ pointers: ["main:s"] });
    const freed = heapNode({ id: "0x1", is_freed: true, status: "freed", pointers: ["main:s"] });
    expect(ownerNode("s->data", [freed, owner])).toBe(owner);
    expect(ownerNode("s.items", [owner])).toBe(owner);
    expect(ownerNode("q->data", [owner])).toBeNull();
    expect(ownerNode("data", [owner])).toBeNull();
  });
});

describe("frame grouping", () => {
  const names = (arrays: readonly ArraySnapshot[]) => arrays.map((a) => a.name);

  it("keeps a caller's matrices on screen while a helper without arrays runs", () => {
    const f = frame("matrix_min_inside");
    expect(f.call_stack).toEqual(["main", "min"]);
    const { inspected, callers, hiddenDeeper } = groupArraysByFrame(f, 1);
    expect(inspected.scope).toMatchObject({ depth: 1, func: "min", isLeaf: true });
    expect(inspected.arrays).toEqual([]);
    expect(callers.map((g) => [g.scope.func, g.scope.line, names(g.arrays)])).toEqual([["main", 30, ["cost", "dp"]]]);
    expect(callers[0]?.scope.locals).toEqual({ i: 1, j: 1 });
    expect(hiddenDeeper).toBe(0);
  });

  it("lists callers innermost first and skips those without arrays", () => {
    const { inspected, callers } = groupArraysByFrame(frame("quicksort_swap_before"), 3);
    expect(inspected.scope.func).toBe("swap");
    expect(inspected.arrays).toEqual([]);
    expect(callers.map((g) => [g.scope.depth, g.scope.func, names(g.arrays)])).toEqual([
      [2, "partition", ["arr"]],
      [0, "main", ["data"]],
    ]);
  });

  it("shows a selected caller's own arrays and counts those of deeper frames", () => {
    const f = frame("quicksort_swap_before");
    const atMain = groupArraysByFrame(f, 0);
    expect(atMain.inspected.scope).toMatchObject({ func: "main", line: 33, isLeaf: false });
    expect(names(atMain.inspected.arrays)).toEqual(["data"]);
    expect(atMain.callers).toEqual([]);
    expect(atMain.hiddenDeeper).toBe(1);
    expect(groupArraysByFrame(f, 2)).toMatchObject({ hiddenDeeper: 0, inspected: { scope: { func: "partition" } } });
    expect(groupArraysByFrame(f, 99).inspected.scope.isLeaf).toBe(true);
  });

  it("puts every array of a snapshot without caller-frame fields in the leaf frame", () => {
    const f = withoutCallerFields(frame("quicksort_swap_before"));
    const { inspected, callers, hiddenDeeper } = groupArraysByFrame(f, 3);
    expect(names(inspected.arrays)).toEqual(["data", "arr"]);
    expect(callers).toEqual([]);
    expect(hiddenDeeper).toBe(0);
    expect(groupArraysByFrame(f, 0)).toMatchObject({ inspected: { scope: { func: "main", line: null }, arrays: [] }, hiddenDeeper: 2 });
  });
});

describe("presentation", () => {
  it("draws numeric arrays as bars and the rest as cells", () => {
    expect(defaultLayout(array(), array().elements.map(toCell))).toBe("bars");
    const words = array({ elements: ['"a"', '"b"', "3"] });
    expect(defaultLayout(words, words.elements.map(toCell))).toBe("cells");
  });

  it("uses cells for struct arrays and very long arrays", () => {
    const compound = array({ is_compound: true });
    expect(defaultLayout(compound, compound.elements.map(toCell))).toBe("cells");
    const long = array({ elements: Array.from({ length: 49 }, (_, i) => i) });
    expect(defaultLayout(long, long.elements.map(toCell))).toBe("cells");
  });

  it("strips array extents from the element type label", () => {
    expect(elementTypeLabel(array({ element_type: "", type: "int[4][5]" }))).toBe("int");
    expect(elementTypeLabel(array({ element_type: "struct Edge" }))).toBe("struct Edge");
  });
});
