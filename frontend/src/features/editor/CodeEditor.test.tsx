import { render, waitFor } from "@testing-library/react";
import * as monaco from "monaco-editor/editor/editor.api";
import type { MockInstance } from "vitest";
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";
import { CodeEditor, type CodeEditorProps } from "./CodeEditor";

vi.hoisted(() => {
  // jsdom has no matchMedia; CodeEditor defines the editor theme through setupMonaco() as soon
  // as it is imported, so the stub must exist before the imports run.
  const query = (media: string): Partial<MediaQueryList> => ({ matches: false, media, addEventListener: () => undefined, removeEventListener: () => undefined });
  vi.stubGlobal("matchMedia", query);
  // Nor ResizeObserver, which Monaco's automaticLayout (on in editorOptions) needs.
  class NoResize {
    observe = () => undefined;
    unobserve = () => undefined;
    disconnect = () => undefined;
  }
  vi.stubGlobal("ResizeObserver", NoResize);
});

const DISMISS_SUGGEST: unknown[] = ["tracelab", "hideSuggestWidget", null];
const DISMISS_HINTS: unknown[] = ["tracelab", "closeParameterHints", null];

const props = (readOnly: boolean): CodeEditorProps => ({
  code: "int main(void) {\n    return 0;\n}\n",
  sourceName: "t.c",
  onChange: () => undefined,
  activeLine: null,
  previousLine: null,
  readOnly,
  readOnlyMessage: "Read-only while a trace is loaded.",
  onShortcut: () => undefined,
  breakpoints: [],
  onBreakpointsChange: () => undefined,
  onCursorLine: () => undefined,
  heat: [],
  unreached: [],
  inlineValue: null,
  resolveHover: null,
});

/** Renders an editable CodeEditor; `trigger` observes the Monaco editor from its creation on. */
async function renderEditable() {
  const create = monaco.editor.create;
  const seen: { editor: monaco.editor.IStandaloneCodeEditor | null; trigger: MockInstance<monaco.editor.IStandaloneCodeEditor["trigger"]> | null } = {
    editor: null,
    trigger: null,
  };
  const creation = vi.spyOn(monaco.editor, "create").mockImplementation((element, options, override) => {
    const editor = create(element, options, override);
    seen.editor = editor;
    seen.trigger = vi.spyOn(editor, "trigger");
    return editor;
  });
  const view = render(<CodeEditor {...props(false)} />);
  // The lane-reservation decorations exist once CodeEditor's effects hold the editor.
  await waitFor(() => {
    const decorations = seen.editor?.getModel()?.getAllDecorations() ?? [];
    expect(decorations.some((d) => d.options.glyphMarginClassName === "tl-lane-reserve")).toBe(true);
  });
  creation.mockRestore();
  if (!seen.trigger) throw new Error("CodeEditor created no Monaco editor");
  return { view, trigger: seen.trigger };
}

describe("CodeEditor read-only switch", () => {
  beforeAll(() => {
    // jsdom has no 2D canvas either; Monaco's overview ruler paints on one every frame.
    const context = new Proxy({}, { get: () => () => undefined }) as unknown as CanvasRenderingContext2D;
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(context);
  });

  afterAll(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("closes the suggest widget and parameter hints when the buffer turns read-only", async () => {
    const { view, trigger } = await renderEditable();
    expect(trigger).not.toHaveBeenCalledWith(...DISMISS_SUGGEST);
    expect(trigger).not.toHaveBeenCalledWith(...DISMISS_HINTS);

    view.rerender(<CodeEditor {...props(true)} />);

    expect(trigger).toHaveBeenCalledWith(...DISMISS_SUGGEST);
    expect(trigger).toHaveBeenCalledWith(...DISMISS_HINTS);
  });
});
