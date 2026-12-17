import { act, render, waitFor } from "@testing-library/react";
import * as monaco from "monaco-editor/editor/editor.api";
import type { MockInstance } from "vitest";
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";
import { editorStore } from "../../session/editorStore";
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

describe("CodeEditor active line", () => {
  beforeAll(() => {
    const context = new Proxy({}, { get: () => () => undefined }) as unknown as CanvasRenderingContext2D;
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(context);
    vi.stubGlobal("matchMedia", (media: string): Partial<MediaQueryList> => ({ matches: false, media, addEventListener: () => undefined, removeEventListener: () => undefined }));
    vi.stubGlobal(
      "ResizeObserver",
      class {
        observe = () => undefined;
        unobserve = () => undefined;
        disconnect = () => undefined;
      },
    );
  });

  afterAll(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  const CODE = Array.from({ length: 40 }, (_, i) => `int line${String(i + 1)};`).join("\n");

  /** Lines in view at the editor's current scroll position. */
  const visibleLines = (instance: monaco.editor.IStandaloneCodeEditor): number[] =>
    instance.getVisibleRanges().flatMap((range) => Array.from({ length: range.endLineNumber - range.startLineNumber + 1 }, (_, i) => range.startLineNumber + i));

  /** Mounts a read-only editor paused on `activeLine` and returns its Monaco instance. */
  async function mountPausedAt(activeLine: number) {
    const create = monaco.editor.create;
    let editor: monaco.editor.IStandaloneCodeEditor | null = null;
    const creation = vi.spyOn(monaco.editor, "create").mockImplementation((element, options, override) => {
      editor = create(element, options, override);
      return editor;
    });
    const view = render(<CodeEditor {...props(true)} code={CODE} activeLine={activeLine} />);
    // The active-line decoration exists once CodeEditor's effects hold the editor.
    await waitFor(() => {
      const decorations = editor?.getModel()?.getAllDecorations() ?? [];
      expect(decorations.some((d) => d.options.className === "tl-active-line")).toBe(true);
    });
    creation.mockRestore();
    const instance = editor as unknown as monaco.editor.IStandaloneCodeEditor;
    const node = instance.getDomNode();
    if (node === null) throw new Error("The editor has no DOM node.");
    return { instance, node, view };
  }

  // A trace loaded before the editor mounts (the static demo opens on one) is revealed
  // against the first, provisional layout; the settled layout must show the line again.
  it("keeps the active line in view when the editor is laid out again", async () => {
    const { instance } = await mountPausedAt(30);
    const reveal = vi.spyOn(instance, "revealLineInCenterIfOutsideViewport");

    instance.layout({ width: 400, height: 120 });

    expect(reveal).toHaveBeenCalledWith(30);
  });

  // Dragging a splitter or toggling the I/O drawer lays the editor out again; a view the
  // user scrolled away from the active line must stay where they left it.
  it("leaves a view the user scrolled away from when the editor is laid out again", async () => {
    const { instance, node } = await mountPausedAt(30);
    instance.layout({ width: 400, height: 120 });
    // The editor scrolls smoothly, so the reveal moves the view over the next animation frames.
    await waitFor(() => {
      expect(visibleLines(instance)).toContain(30);
    });

    node.dispatchEvent(new WheelEvent("wheel", { deltaY: -400 }));
    instance.setScrollTop(0);
    const reveal = vi.spyOn(instance, "revealLineInCenterIfOutsideViewport");
    instance.layout({ width: 400, height: 100 });

    expect(reveal).not.toHaveBeenCalled();
    expect(instance.getScrollTop()).toBe(0);
  });

  it("leaves a line another panel revealed when the editor is laid out again", async () => {
    const { instance } = await mountPausedAt(30);
    instance.layout({ width: 400, height: 120 });

    act(() => {
      editorStore.getState().revealLine(2);
    });
    const reveal = vi.spyOn(instance, "revealLineInCenterIfOutsideViewport");
    instance.layout({ width: 400, height: 100 });

    expect(reveal).not.toHaveBeenCalled();
  });

  it("ignores reveal requests for lines outside the buffer", async () => {
    const { instance } = await mountPausedAt(30);
    const reveal = vi.spyOn(instance, "revealLineInCenter");
    const place = vi.spyOn(instance, "setPosition");

    // Written straight into the store: the editor must not rely on revealLine()'s own guard.
    [0, -1, 2.5, 41].forEach((line, nonce) => {
      act(() => {
        editorStore.setState({ reveal: { line, tone: "info", nonce: 100 + nonce } });
      });
    });
    expect(reveal).not.toHaveBeenCalled();
    expect(place).not.toHaveBeenCalled();

    act(() => {
      editorStore.getState().revealLine(2);
    });
    expect(reveal).toHaveBeenCalledWith(2, monaco.editor.ScrollType.Smooth);
  });

  it("keeps the next stop in view again after the user scrolled", async () => {
    const { instance, node, view } = await mountPausedAt(30);
    node.dispatchEvent(new WheelEvent("wheel", { deltaY: -400 }));

    view.rerender(<CodeEditor {...props(true)} code={CODE} activeLine={35} />);
    const reveal = vi.spyOn(instance, "revealLineInCenterIfOutsideViewport");
    instance.layout({ width: 400, height: 120 });

    expect(reveal).toHaveBeenCalledWith(35);
  });
});
