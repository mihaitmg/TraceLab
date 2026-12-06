/** Trace-derived editor overlays for the buffer on screen: execution heat and unreached blocks. */
import { useMemo } from "react";
import { lexC } from "../../lib/cLexer";
import { singleSourceMapper } from "../../session/sourceFiles";
import { selectIsLive, useTrace } from "../../session/traceStore";
import { codeBlocks, type LineRange } from "./codeBlocks";
import { type LineHeat, lineHeat, unreachedFor } from "./coverage";

export interface EditorOverlays {
  heat: LineHeat[];
  unreached: LineRange[];
}

export function useEditorOverlays(code: string, file: string): EditorOverlays {
  const frames = useTrace((s) => s.frames);
  const cursor = useTrace((s) => s.cursor);
  const live = useTrace(selectIsLive);
  const recordedCode = useTrace((s) => s.lastRequest?.code ?? null);
  const blocks = useMemo(() => codeBlocks(lexC(code)), [code]);
  const toBuffer = useMemo(() => singleSourceMapper(file), [file]);
  const heat = useMemo(() => lineHeat(frames, cursor, file, toBuffer), [frames, cursor, file, toBuffer]);
  const unreached = useMemo(
    () => unreachedFor({ live, frames, recordedCode, code, file, toBuffer, blocks }),
    [live, frames, recordedCode, code, file, toBuffer, blocks],
  );
  return { heat, unreached };
}
