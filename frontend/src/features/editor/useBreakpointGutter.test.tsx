import { act, renderHook } from "@testing-library/react";
import * as monaco from "monaco-editor/editor/editor.api";
import { afterEach, describe, expect, it, vi } from "vitest";
import { workspaceStore } from "../../session/workspaceStore";
import { type BreakpointGutterArgs, useBreakpointGutter } from "./useBreakpointGutter";

vi.hoisted(() => {
  // jsdom has neither; Monaco's theme setup and automatic layout need them at import time.
  const query = (media: string): Partial<MediaQueryList> => ({ matches: false, media, addEventListener: () => undefined, removeEventListener: () => undefined });
  vi.stubGlobal("matchMedia", query);
  class NoResize {
    observe = () => undefined;
    unobserve = () => undefined;
    disconnect = () => undefined;
  }
  vi.stubGlobal("ResizeObserver", NoResize);
});

const CODE = "int main(void) {\n    int x = 1;\n    return x;\n}\n";
const editors: monaco.editor.IStandaloneCodeEditor[] = [];

function makeEditor() {
  const host = document.createElement("div");
  document.body.append(host);
  const editor = monaco.editor.create(host, { value: CODE });
  editors.push(editor);
  const model = editor.getModel()!;
  return { editor, model, widths: vi.spyOn(model, "getLinesContent") };
}

/** Insert a blank line above line 1, as typing Enter at the start of the file does. */
function insertLineAtTop(model: monaco.editor.ITextModel) {
  act(() => {
    model.applyEdits([{ range: new monaco.Range(1, 1, 1, 1), text: "\n" }]);
  });
}

afterEach(() => {
  for (const editor of editors.splice(0)) {
    editor.getModel()?.dispose();
    editor.dispose();
  }
  act(() => {
    workspaceStore.getState().setWindow(null);
  });
});

describe("useBreakpointGutter", () => {
  it("copies no line widths while there are no breakpoints and no recording window", () => {
    const { editor, model, widths } = makeEditor();
    const onChange = vi.fn();
    renderHook(() => {
      useBreakpointGutter(editor, { lines: [], activeLine: null, onChange });
    });
    insertLineAtTop(model);
    insertLineAtTop(model);
    expect(widths).not.toHaveBeenCalled();
    expect(onChange).not.toHaveBeenCalled();
  });

  it("moves a breakpoint set after untracked edits with the next edit", () => {
    const { editor, model } = makeEditor();
    const onChange = vi.fn();
    const initialProps: BreakpointGutterArgs = { lines: [], activeLine: null, onChange };
    const { rerender } = renderHook((args: BreakpointGutterArgs) => {
      useBreakpointGutter(editor, args);
    }, { initialProps });
    insertLineAtTop(model);
    rerender({ lines: [3], activeLine: null, onChange });
    insertLineAtTop(model);
    expect(onChange).toHaveBeenLastCalledWith([4]);
  });

  it("tracks line widths while a recording window is set", () => {
    const { editor, model, widths } = makeEditor();
    renderHook(() => {
      useBreakpointGutter(editor, { lines: [], activeLine: null, onChange: vi.fn() });
    });
    act(() => {
      workspaceStore.getState().setWindow({ start: { line: 3, hit: 1 }, stop: null });
    });
    insertLineAtTop(model);
    expect(widths).toHaveBeenCalled();
    expect(workspaceStore.getState().window?.start?.line).toBe(4);
  });
});
