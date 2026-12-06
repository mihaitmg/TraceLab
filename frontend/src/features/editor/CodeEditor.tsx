/**
 * Monaco C editor. Every overlay is one decoration layer with its own Monaco channels
 * (see decorations.ts): the execution line (whole-line tint, right-lane arrow, ruler
 * mark), Valgrind diagnostics and live memory-safety warnings (centre lane), click-to-jump
 * flashes, breakpoints (left lane, toggled in the gutter), execution heat (line-decoration
 * strip), dimmed blocks with no recorded stop, the active line's inline values and hover
 * values of the current stop (else the word's static declaration). Debugger shortcuts are
 * bound while the editor has focus, and the caret line is reported for run-to-cursor. C
 * IntelliSense (completions and signature help, see useCIntellisense.ts) works while the
 * buffer is editable; turning read-only closes any open suggest or parameter-hints widget.
 */
import Editor, { type OnMount } from "@monaco-editor/react";
import { useEffect, useMemo, useRef, useState } from "react";
import { EDITOR_THEME, type MonacoEditor, setupMonaco } from "./monacoSetup";
import { useEditorRequests } from "../../session/editorStore";
import type { EditorMarker } from "../audit/auditModel";
import type { SafetyMarker } from "../safety/memorySafety";
import type { ShortcutAction } from "../controls/shortcuts";
import { EDITOR_KEYBINDINGS } from "../controls/shortcuts";
import type { LineRange } from "./codeBlocks";
import type { LineHeat } from "./coverage";
import { auditLayer, executionLayer, flashLayer, heatLayer, inlineValuesLayer, laneReservationLayer, safetyLayer, unreachedLayer } from "./decorations";
import { editorOptions } from "./editorOptions";
import type { HoverResolver } from "./hoverValues";
import type { InlineValue } from "./inlineValues";
import { useBreakpointGutter } from "./useBreakpointGutter";
import { useCIntellisense } from "./useCIntellisense";
import { useDecorationLayer } from "./useDecorationLayer";
import { useValueHover } from "./useValueHover";

const monacoApi = setupMonaco();

/** How long a revealed line stays highlighted. */
const FLASH_MS = 1800;

/** Keeps all three glyph lanes rendered for the editor's lifetime. */
const LANE_RESERVATION = laneReservationLayer();

/** Input in the editor that means the user is moving the view themselves. */
const USER_VIEW_EVENTS = ["wheel", "pointerdown", "keydown", "touchstart"] as const;

export interface CodeEditorProps {
  code: string;
  /** The buffer's source file name; symbol indexes are kept per file. */
  sourceName: string;
  onChange: (code: string) => void;
  activeLine: number | null;
  /** The previous stop's line, drawn faintly so jumps between lines are easy to follow. */
  previousLine: number | null;
  readOnly: boolean;
  readOnlyMessage: string;
  onShortcut: (action: ShortcutAction) => void;
  /** Breakpoint lines of this buffer. */
  breakpoints: readonly number[];
  onBreakpointsChange: (lines: number[]) => void;
  /** The caret moved to `line`. */
  onCursorLine: (line: number) => void;
  /** Stops per line up to the current step. */
  heat: readonly LineHeat[];
  /** Blocks with no recorded stop (empty unless a finished recording of this code is loaded). */
  unreached: readonly LineRange[];
  /** Values of the variables the active line mentions, at the current stop. */
  inlineValue: InlineValue | null;
  /** Hover values of the current stop; `null` without a recording. */
  resolveHover: HoverResolver | null;
  /** Lines with Valgrind diagnostics for the code shown (empty when the report is outdated). */
  auditMarkers?: readonly EditorMarker[];
  /** Lines whose last execution, just before the current step, read or wrote unsafe memory. */
  safetyMarkers?: readonly SafetyMarker[];
}

const NO_MARKERS: readonly EditorMarker[] = [];
const NO_SAFETY_MARKERS: readonly SafetyMarker[] = [];

/** Lines of `code` as Monaco splits them. */
const splitLines = (code: string): string[] => code.split(/\r\n|\r|\n/);
const countLines = (code: string): number => splitLines(code).length;

export function CodeEditor({
  code,
  sourceName,
  onChange,
  activeLine,
  previousLine,
  readOnly,
  readOnlyMessage,
  onShortcut,
  breakpoints,
  onBreakpointsChange,
  onCursorLine,
  heat,
  unreached,
  inlineValue,
  resolveHover,
  auditMarkers = NO_MARKERS,
  safetyMarkers = NO_SAFETY_MARKERS,
}: CodeEditorProps) {
  const [editor, setEditor] = useState<MonacoEditor | null>(null);
  const [expiredFlash, setExpiredFlash] = useState<number | null>(null);
  const reveal = useEditorRequests((s) => s.reveal);
  const shortcutRef = useRef(onShortcut);
  const cursorRef = useRef(onCursorLine);
  /** Whether layout changes keep the active line in view (until the user takes the view). */
  const followActiveLine = useRef(true);

  useEffect(() => {
    shortcutRef.current = onShortcut;
    cursorRef.current = onCursorLine;
  }, [onShortcut, onCursorLine]);

  const handleMount: OnMount = (instance) => {
    // The editor instance comes from our locally bundled Monaco (see monacoSetup.ts).
    for (const binding of EDITOR_KEYBINDINGS) {
      let keybinding: number = monacoApi.KeyCode[binding.key];
      if (binding.shift) keybinding |= monacoApi.KeyMod.Shift;
      if (binding.ctrlCmd) keybinding |= monacoApi.KeyMod.CtrlCmd;
      instance.addCommand(keybinding, () => {
        shortcutRef.current(binding.action);
      });
    }
    // Rainbow brackets would override the theme's punctuation colour for ( ) [ ] { }. It is a
    // text-model option in standalone Monaco (the editor-level option never reaches the model).
    const plainBrackets = () => {
      instance.getModel()?.updateOptions({ bracketColorizationOptions: { enabled: false, independentColorPoolPerBracketType: false } });
    };
    plainBrackets();
    instance.onDidChangeModel(plainBrackets);
    setEditor(instance);
  };

  useEffect(() => {
    if (!editor) return;
    const subscription = editor.onDidChangeCursorPosition((event) => {
      cursorRef.current(event.position.lineNumber);
    });
    return () => {
      subscription.dispose();
    };
  }, [editor]);

  // Monaco can leave the line-number margin one row out of step with the text after a value
  // flush that lands in the same frame as an option change (importing a recording swaps the
  // code and turns the editor read-only at once): gutter labels and clicks then disagree by a
  // line. A layout pass during the flush makes every view part render from fresh state.
  useEffect(() => {
    if (!editor) return;
    const subscription = editor.onDidChangeModelContent((event) => {
      if (event.isFlush) editor.layout();
    });
    return () => {
      subscription.dispose();
    };
  }, [editor]);

  const execution = useMemo(() => executionLayer(activeLine, previousLine, countLines(code)), [activeLine, previousLine, code]);
  const audit = useMemo(() => auditLayer(auditMarkers, countLines(code)), [auditMarkers, code]);
  const safety = useMemo(() => safetyLayer(safetyMarkers, countLines(code)), [safetyMarkers, code]);
  const flash = useMemo(() => flashLayer(reveal !== null && reveal.nonce !== expiredFlash ? reveal : null, countLines(code)), [reveal, expiredFlash, code]);

  const heatBars = useMemo(() => heatLayer(heat, countLines(code)), [heat, code]);
  const dimmed = useMemo(() => {
    // Line widths come from the code itself: during render the model may still hold the
    // previous code (the editor wrapper syncs it in an effect).
    const lines = splitLines(code);
    return unreachedLayer(
      unreached.filter((range) => range.endLine <= lines.length),
      (line) => (lines[line - 1]?.length ?? 0) + 1,
    );
  }, [unreached, code]);
  const values = useMemo(() => {
    const lines = splitLines(code);
    if (inlineValue === null || inlineValue.line > lines.length) return [];
    return inlineValuesLayer(inlineValue, (line) => (lines[line - 1]?.length ?? 0) + 1);
  }, [inlineValue, code]);

  useDecorationLayer(editor, LANE_RESERVATION);
  useDecorationLayer(editor, execution);
  useDecorationLayer(editor, audit);
  useDecorationLayer(editor, safety);
  useDecorationLayer(editor, flash);
  useDecorationLayer(editor, heatBars);
  useDecorationLayer(editor, dimmed);
  useDecorationLayer(editor, values);
  useValueHover(editor, resolveHover, sourceName);
  useCIntellisense(editor, sourceName);
  useBreakpointGutter(editor, { lines: breakpoints, activeLine, onChange: onBreakpointsChange });

  // A widget open when the buffer locks (Ctrl+Enter starts a trace) closes with it: Monaco
  // stops new suggestions on a read-only editor but leaves open ones on screen.
  useEffect(() => {
    if (!editor || !readOnly) return;
    editor.trigger("tracelab", "hideSuggestWidget", null);
    editor.trigger("tracelab", "closeParameterHints", null);
  }, [editor, readOnly]);

  // Monaco moves the scroll position itself during a layout, so the user taking over the
  // view is read from their input in the editor (wheel, pointer, keys, touch).
  useEffect(() => {
    if (!editor) return;
    const node = editor.getDomNode();
    if (!node) return;
    const release = () => {
      followActiveLine.current = false;
    };
    for (const type of USER_VIEW_EVENTS) node.addEventListener(type, release, { capture: true, passive: true });
    return () => {
      for (const type of USER_VIEW_EVENTS) node.removeEventListener(type, release, { capture: true });
    };
  }, [editor]);

  useEffect(() => {
    if (!editor || activeLine === null || activeLine < 1 || activeLine > countLines(code)) return;
    followActiveLine.current = true;
    editor.revealLineInCenterIfOutsideViewport(activeLine);
    // A trace loaded before the editor mounts (the static demo opens on one) is revealed
    // against a provisional layout; reveal it again once the editor is laid out for real,
    // and on later layouts (a splitter drag, the I/O drawer) until the user takes the view.
    const subscription = editor.onDidLayoutChange(() => {
      if (followActiveLine.current) editor.revealLineInCenterIfOutsideViewport(activeLine);
    });
    return () => {
      subscription.dispose();
    };
  }, [editor, activeLine, code]);

  useEffect(() => {
    if (!editor || !reveal) return;
    if (reveal.line > (editor.getModel()?.getLineCount() ?? 0)) return;
    followActiveLine.current = false;
    editor.revealLineInCenter(reveal.line, monacoApi.editor.ScrollType.Smooth);
    editor.setPosition({ lineNumber: reveal.line, column: 1 });
    const timer = window.setTimeout(() => {
      setExpiredFlash(reveal.nonce);
    }, FLASH_MS);
    return () => {
      window.clearTimeout(timer);
    };
  }, [editor, reveal]);

  return (
    <Editor
      height="100%"
      language="c"
      theme={EDITOR_THEME}
      value={code}
      onChange={(value) => {
        onChange(value ?? "");
      }}
      onMount={handleMount}
      loading={<div className="p-4 font-mono text-xs text-slate-500">Loading editor…</div>}
      options={editorOptions(readOnly, readOnlyMessage)}
    />
  );
}
