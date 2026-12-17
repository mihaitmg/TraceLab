/**
 * Pure view model for 1D arrays and 2D matrices.
 *
 * Nothing here infers meaning from variable names: subscript cursors come from the
 * backend's syntactically proven `active_indices`, source slots of loaded values from
 * `value_origins`, matrix coordinates from the resolved `access` expression, and the
 * frame that owns an array from its `frame_depth`.
 */
import type { ArrayElement, ArraySnapshot, ExecutionSnapshot, GraphNode, Scalar } from "../../api/contracts";
import { isCompoundElement } from "../../api/contracts";
import { classifyValue } from "../../lib/format";
import { arrayDepth, type FrameScope, leafDepth, scopeAt } from "../../session/frames";

export const INFINITY = "∞";

// ------------------------------------------------------------------ cells
export interface Cell {
  text: string;
  /** Bar magnitude; `null` for values without a numeric reading (strings, ∞). */
  metric: number | null;
  isInfinity: boolean;
  /** Struct elements: their scalar fields in declaration order. */
  fields: [string, Scalar][] | null;
}

function numeric(value: Scalar): number | null {
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  const text = value.trim();
  if (!/^-?\d+(\.\d+)?(e[+-]?\d+)?$/i.test(text)) return null;
  const parsed = Number(text);
  return Number.isFinite(parsed) ? parsed : null;
}

export function isInfinity(value: unknown): boolean {
  return value === INFINITY || value === `-${INFINITY}`;
}

export function toCell(element: ArrayElement): Cell {
  if (isCompoundElement(element)) {
    const fields = Object.entries(element.fields).filter((e): e is [string, Scalar] => e[1] !== undefined);
    return {
      text: element.label || fields.map(([k, v]) => `${k}: ${String(v)}`).join(", "),
      metric: numeric(element.value),
      isInfinity: isInfinity(element.value),
      fields,
    };
  }
  return { text: String(element), metric: numeric(element), isInfinity: isInfinity(element), fields: null };
}

export function maxMagnitude(cells: readonly Cell[]): number {
  let max = 0;
  for (const cell of cells) if (cell.metric !== null) max = Math.max(max, Math.abs(cell.metric));
  return max || 1;
}

/** Bar height in percent: never invisible, ∞ drawn full height. */
export function barHeight(cell: Cell, max: number): number {
  if (cell.isInfinity) return 100;
  if (cell.metric === null) return 10;
  return Math.max(6, Math.round((Math.abs(cell.metric) / max) * 100));
}

// ------------------------------------------------------------------ cursors
export interface Cursor {
  name: string;
  index: number;
  outOfBounds: boolean;
}

export interface CursorLayout {
  cursors: Cursor[];
  bySlot: Map<number, string[]>;
}

export function cursorLayout(array: Pick<ArraySnapshot, "active_indices">, length: number): CursorLayout {
  const cursors: Cursor[] = [];
  const bySlot = new Map<number, string[]>();
  for (const [name, index] of Object.entries(array.active_indices)) {
    if (index === undefined || !Number.isInteger(index)) continue;
    const outOfBounds = index < 0 || index >= length;
    cursors.push({ name, index, outOfBounds });
    if (!outOfBounds) bySlot.set(index, [...(bySlot.get(index) ?? []), name]);
  }
  return { cursors, bySlot };
}

// ------------------------------------------------------------------ value origins
export interface OriginMark {
  variable: string;
  value: Scalar | undefined;
}

/**
 * Slots a scalar local was loaded from (`int pivot = arr[high];`), keyed by slot.
 * The value shown is the local's current value, which can differ from the slot once
 * the array is mutated; the slot stays the syntactic source.
 */
export function originSlots(
  arrayName: string,
  length: number,
  frame: Pick<ExecutionSnapshot, "value_origins" | "stack_frames">,
): Map<number, OriginMark[]> {
  const marks = new Map<number, OriginMark[]>();
  for (const [variable, origin] of Object.entries(frame.value_origins)) {
    if (origin?.array !== arrayName || origin.index < 0 || origin.index >= length) continue;
    const mark = { variable, value: frame.stack_frames.locals[variable] };
    marks.set(origin.index, [...(marks.get(origin.index) ?? []), mark]);
  }
  return marks;
}

// ------------------------------------------------------------------ diffs
function sameShape(a: ArraySnapshot, b: ArraySnapshot): boolean {
  return a.kind === b.kind && a.type === b.type && a.element_type === b.element_type;
}

/** The owning frame's depth, or `undefined` from a backend that predates `frame_depth`. */
function ownerDepth(array: ArraySnapshot): number | undefined {
  return (array as { frame_depth?: number | null }).frame_depth ?? undefined;
}

/**
 * The same array in the previous stop: same name and owning frame, so a recursive call's
 * copy is never diffed against its caller's. Without frame depths, the name alone.
 */
export function findPrevious(array: ArraySnapshot, previous: ExecutionSnapshot | null): ArraySnapshot | null {
  if (!previous) return null;
  const depth = ownerDepth(array);
  const match = previous.arrays.find((a) => {
    if (a.name !== array.name) return false;
    const other = ownerDepth(a);
    return depth === undefined || other === undefined || other === depth;
  });
  return match && sameShape(match, array) ? match : null;
}

function elementKey(element: ArrayElement | undefined): string {
  if (element === undefined) return "";
  return isCompoundElement(element) ? JSON.stringify(element.fields) : String(element);
}

/** Slots whose value differs from the same array in the previous stop. */
export function changedSlots(current: ArraySnapshot, previous: ArraySnapshot | null): Set<number> {
  const changed = new Set<number>();
  if (!previous) return changed;
  current.elements.forEach((element, i) => {
    if (i < previous.elements.length && elementKey(element) !== elementKey(previous.elements[i])) changed.add(i);
  });
  return changed;
}

export function changedCells(current: ArraySnapshot, previous: ArraySnapshot | null): Set<string> {
  const changed = new Set<string>();
  const before = previous?.rows;
  if (!before || !current.rows) return changed;
  current.rows.forEach((row, r) => {
    row.forEach((value, c) => {
      const old = before[r]?.[c];
      if (old !== undefined && String(old) !== String(value)) changed.add(cellKey(r, c));
    });
  });
  return changed;
}

export function cellKey(row: number, col: number): string {
  return `${String(row)}:${String(col)}`;
}

// ------------------------------------------------------------------ matrices
export function isMatrix(array: ArraySnapshot): boolean {
  return array.kind === "matrix" && Array.isArray(array.rows);
}

export interface MatrixGeometry {
  rows: Scalar[][];
  rowCount: number;
  colCount: number;
}

export function matrixGeometry(array: ArraySnapshot): MatrixGeometry {
  const rows = array.rows ?? [];
  const rowCount = array.dimensions?.[0] ?? rows.length;
  const colCount = array.dimensions?.[1] ?? rows.reduce((m, r) => Math.max(m, r.length), 0);
  return { rows, rowCount, colCount };
}

export interface AxisAccess {
  expression: string;
  value: number;
  inBounds: boolean;
}

export interface MatrixFocus {
  row: AxisAccess | null;
  col: AxisAccess | null;
  /** In-bounds target cell (`[row][col]`), when both coordinates resolve inside the matrix. */
  target: { row: number; col: number } | null;
  description: string | null;
}

export function matrixFocus(array: ArraySnapshot, geometry: MatrixGeometry): MatrixFocus {
  const access = array.access;
  const axis = (expression: string | null | undefined, value: number | null | undefined, size: number): AxisAccess | null =>
    expression != null && value != null ? { expression, value, inBounds: value >= 0 && value < size } : null;
  const row = axis(access?.row_var, access?.row_val, geometry.rowCount);
  const col = axis(access?.col_var, access?.col_val, geometry.colCount);
  const target = row?.inBounds && col?.inBounds ? { row: row.value, col: col.value } : null;
  return { row, col, target, description: access?.target_repr ?? null };
}

// ------------------------------------------------------------------ ownership
/** `int **grid` style matrices: the local holding the matrix is itself a heap pointer. */
export function isPointerMatrix(array: ArraySnapshot, locals: Readonly<Record<string, Scalar | undefined>>): boolean {
  return array.kind === "matrix" && classifyValue(locals[array.name]) === "pointer";
}

/** For buffers reached through a struct (`s->data`), the heap struct that owns them. */
export function ownerNode(arrayName: string, nodes: readonly GraphNode[]): GraphNode | null {
  const match = /^([A-Za-z_]\w*)\s*(?:->|\.)/.exec(arrayName);
  const owner = match?.[1];
  if (!owner) return null;
  return nodes.find((n) => !n.is_freed && n.pointers.some((p) => p.split(":").pop() === owner)) ?? null;
}

// ------------------------------------------------------------------ presentation
export type ArrayLayout = "bars" | "cells";

export const MAX_BAR_ELEMENTS = 48;

export function defaultLayout(array: ArraySnapshot, cells: readonly Cell[]): ArrayLayout {
  if (array.is_compound || cells.length > MAX_BAR_ELEMENTS) return "cells";
  const numericCount = cells.filter((c) => c.metric !== null || c.isInfinity).length;
  return numericCount >= Math.ceil(cells.length / 2) ? "bars" : "cells";
}

export function elementTypeLabel(array: ArraySnapshot): string {
  return (array.element_type || array.type || "int").replace(/\[.*$/, "").trim();
}

// ------------------------------------------------------------------ frames
export interface ArrayGroup {
  scope: FrameScope;
  arrays: ArraySnapshot[];
}

export interface FrameArrays {
  /** Arrays of the inspected frame (the leaf unless a caller is selected). */
  inspected: ArrayGroup;
  /** Callers of the inspected frame that hold arrays, innermost first. */
  callers: ArrayGroup[];
  /** Arrays owned by frames deeper than the inspected one (hidden while it is selected). */
  hiddenDeeper: number;
}

/**
 * Arrays grouped by the frame that owns them, as seen from the frame at `depth`: its own
 * arrays first, then each caller's (a helper such as `min()` has none of its own while
 * `main()` still holds `dp`). Frames deeper than `depth` are not part of that view.
 */
export function groupArraysByFrame(frame: ExecutionSnapshot, depth: number): FrameArrays {
  const leaf = leafDepth(frame);
  const inspectedAt = Math.min(leaf, Math.max(0, depth));
  const byDepth = new Map<number, ArraySnapshot[]>();
  let hiddenDeeper = 0;
  for (const array of frame.arrays) {
    const owner = arrayDepth(array, frame);
    if (owner > inspectedAt) hiddenDeeper++;
    else byDepth.set(owner, [...(byDepth.get(owner) ?? []), array]);
  }
  const group = (d: number): ArrayGroup | null => {
    const scope = scopeAt(frame, d);
    return scope ? { scope, arrays: byDepth.get(d) ?? [] } : null;
  };
  const callers: ArrayGroup[] = [];
  for (let d = inspectedAt - 1; d >= 0; d--) {
    const found = group(d);
    if (found && found.arrays.length > 0) callers.push(found);
  }
  const inspected = group(inspectedAt) ?? {
    scope: { depth: inspectedAt, func: frame.call_stack[inspectedAt] ?? "", line: null, locals: {}, hazards: {}, isLeaf: inspectedAt === leaf },
    arrays: byDepth.get(inspectedAt) ?? [],
  };
  return { inspected, callers, hiddenDeeper };
}
