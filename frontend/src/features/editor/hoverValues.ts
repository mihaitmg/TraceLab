/**
 * Hover values in the editor: a word resolves in the activation of the function the hovered
 * line belongs to — the caller picked in the call stack when it runs that function, else the
 * innermost activation of it. Functions not on the stack answer nothing.
 */
import type { ArraySnapshot, ExecutionSnapshot, LocalHazard } from "../../api/contracts";
import { arrayDepth, type FrameRef, type FrameScope, retainSelection, scopeAt } from "../../session/frames";
import { type CodeBlock, functionAt } from "./codeBlocks";
import { formatValue } from "./inlineValues";
import { markdownText } from "./markdown";

export type HoverResolver = (line: number, word: string, isMember: boolean) => string | null;

const MAX_ARRAY_ITEMS = 16;

export function scopeForLine(frame: ExecutionSnapshot, selected: FrameRef | null, blocks: readonly CodeBlock[], line: number): FrameScope | null {
  const func = functionAt(blocks, line)?.name;
  if (!func) return null;
  const picked = retainSelection(selected, frame);
  if (picked?.func === func) return scopeAt(frame, picked.depth);
  for (let depth = frame.call_stack.length - 1; depth >= 0; depth--) {
    if (frame.call_stack[depth] === func) return scopeAt(frame, depth);
  }
  return null;
}

export function arraysAtDepth(frame: ExecutionSnapshot, depth: number): ArraySnapshot[] {
  return frame.arrays.filter((array) => arrayDepth(array, frame) === depth);
}

function arrayItems(array: ArraySnapshot): string[] {
  if (array.kind === "matrix") return (array.rows ?? []).map((row) => `{${row.map((v) => formatValue(v)).join(", ")}}`);
  return array.elements.map((element) => (typeof element === "object" ? "{…}" : formatValue(element)));
}

function hazardText(hazard: LocalHazard): string {
  if (hazard.kind === "dangling") return `dangling: points to freed block ${hazard.address ?? "?"}`;
  return hazard.kind === "uaf_read" ? "value read from freed memory" : "value read out of bounds";
}

export function hoverMarkdown(word: string, scope: FrameScope, arrays: readonly ArraySnapshot[]): string | null {
  const array = arrays.find((a) => a.name === word);
  let text: string;
  if (array) {
    const items = arrayItems(array);
    const shown = items.slice(0, MAX_ARRAY_ITEMS).join(", ") + (items.length > MAX_ARRAY_ITEMS ? ", …" : "");
    text = `**${markdownText(word)}** ${markdownText(array.type)} = ${markdownText(`{${shown}}`)}`;
  } else {
    const value = scope.locals[word];
    if (value === undefined) return null;
    text = `**${markdownText(word)}** = ${markdownText(formatValue(value))} · ${markdownText(`in ${scope.func}()`)}`;
  }
  const hazard = scope.hazards[word];
  return hazard ? `${text}\n\n${markdownText(hazardText(hazard))}` : text;
}

export function makeHoverResolver(frame: ExecutionSnapshot | null, selected: FrameRef | null, blocks: readonly CodeBlock[]): HoverResolver | null {
  if (!frame) return null;
  return (line, word, isMember) => {
    if (isMember) return null;
    const scope = scopeForLine(frame, selected, blocks, line);
    return scope ? hoverMarkdown(word, scope, arraysAtDepth(frame, scope.depth)) : null;
  };
}
