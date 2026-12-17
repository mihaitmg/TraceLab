/**
 * Trace-derived editor overlays for the buffer on screen: execution heat, unreached blocks,
 * the active line's inline values and the hover-value resolver.
 */
import { useMemo } from "react";
import { lexC, tokensOnLine } from "../../lib/cLexer";
import { leafDepth, scopeAt } from "../../session/frames";
import { singleSourceMapper } from "../../session/sourceFiles";
import { selectCurrentFrame, selectIsLive, useTrace } from "../../session/traceStore";
import { codeBlocks, type LineRange } from "./codeBlocks";
import { type LineHeat, lineHeat, unreachedFor } from "./coverage";
import { arraysAtDepth, type HoverResolver, makeHoverResolver } from "./hoverValues";
import { type InlineValue, inlineValueText } from "./inlineValues";

export interface EditorOverlays {
  heat: LineHeat[];
  unreached: LineRange[];
  inlineValue: InlineValue | null;
  resolveHover: HoverResolver | null;
}

const NO_HEAT: LineHeat[] = [];

/** `withHeat`: whether execution heat is drawn; it is worked out only then. */
export function useEditorOverlays(code: string, file: string, withHeat: boolean): EditorOverlays {
  const frames = useTrace((s) => s.frames);
  const cursor = useTrace((s) => s.cursor);
  const live = useTrace(selectIsLive);
  const recordedCode = useTrace((s) => s.lastRequest?.code ?? null);
  const frame = useTrace(selectCurrentFrame);
  const selected = useTrace((s) => s.selectedFrame);
  const tokens = useMemo(() => lexC(code), [code]);
  const blocks = useMemo(() => codeBlocks(tokens), [tokens]);
  const toBuffer = useMemo(() => singleSourceMapper(file), [file]);
  const heat = useMemo(() => (withHeat ? lineHeat(frames, cursor, file, toBuffer) : NO_HEAT), [withHeat, frames, cursor, file, toBuffer]);
  const unreached = useMemo(
    () => unreachedFor({ live, frames, recordedCode, code, file, toBuffer, blocks }),
    [live, frames, recordedCode, code, file, toBuffer, blocks],
  );
  const inlineValue = useMemo(() => {
    if (!frame || toBuffer(frame.source_file) !== file) return null;
    const leaf = scopeAt(frame, leafDepth(frame));
    if (!leaf) return null;
    const text = inlineValueText(tokensOnLine(tokens, frame.line), { locals: leaf.locals, arrays: arraysAtDepth(frame, leaf.depth) });
    return text === null ? null : { line: frame.line, text };
  }, [frame, tokens, file, toBuffer]);
  const resolveHover = useMemo(() => makeHoverResolver(frame, selected, blocks), [frame, selected, blocks]);
  return { heat, unreached, inlineValue, resolveHover };
}
