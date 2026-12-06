import { renderHook } from "@testing-library/react";
import * as monaco from "monaco-editor/editor/editor.api";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { withCursor } from "../../test/cursor";
import type { HoverResolver } from "./hoverValues";
import { staticHoverAt } from "./intellisense/staticHover";
import { useValueHover } from "./useValueHover";

vi.hoisted(() => {
  // jsdom has no matchMedia; useValueHover defines the editor theme through setupMonaco() as
  // soon as it is imported, so the stub must exist before the imports run.
  const query = (media: string): Partial<MediaQueryList> => ({ matches: false, media, addEventListener: () => undefined, removeEventListener: () => undefined });
  vi.stubGlobal("matchMedia", query);
});

// The real static hover, observed: the precedence rule is that it is not even computed while a
// runtime value exists.
vi.mock("./intellisense/staticHover", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./intellisense/staticHover")>();
  return { ...actual, staticHoverAt: vi.fn(actual.staticHoverAt) };
});

const SOURCE = ["int counter = 0;", "int main(void) {", "    ‸counter += 1;", "    return 0;", "}"].join("\n");
const token = new monaco.CancellationTokenSource().token;
const editors: monaco.editor.IStandaloneCodeEditor[] = [];

/** Mounts the hook on a real editor and hovers the word at the caret through its provider. */
async function hoverWith(resolve: HoverResolver | null) {
  const { code, line, column } = withCursor(SOURCE);
  const register = vi.spyOn(monaco.languages, "registerHoverProvider");
  const host = document.createElement("div");
  document.body.append(host);
  const editor = monaco.editor.create(host, { value: code, language: "c" });
  editors.push(editor);
  renderHook(() => {
    useValueHover(editor, resolve, "t.c");
  });
  const provider = register.mock.calls[0]?.[1];
  register.mockRestore();
  const model = editor.getModel();
  if (!provider || !model) throw new Error("useValueHover registered no hover provider");
  return provider.provideHover(model, new monaco.Position(line, column), token);
}

describe("useValueHover", () => {
  beforeAll(() => {
    // jsdom has no 2D canvas; Monaco's overview ruler asks for one when the editor is built.
    const context = new Proxy({}, { get: () => () => undefined }) as unknown as CanvasRenderingContext2D;
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(context);
  });

  afterEach(() => {
    vi.mocked(staticHoverAt).mockClear();
    for (const editor of editors.splice(0)) {
      editor.getContainerDomNode().remove();
      editor.dispose();
    }
  });

  afterAll(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("shows the runtime value and never computes the static hover", async () => {
    const resolve = vi.fn<HoverResolver>(() => "**counter** = 3");
    const hover = await hoverWith(resolve);
    expect(hover?.contents).toEqual([{ value: "**counter** = 3" }]);
    expect(hover?.range).toEqual({ startLineNumber: 3, startColumn: 5, endLineNumber: 3, endColumn: 12 });
    expect(resolve).toHaveBeenCalledWith(3, "counter", false);
    expect(staticHoverAt).not.toHaveBeenCalled();
  });

  it.each([
    ["the runtime has no value", vi.fn<HoverResolver>(() => null)],
    ["there is no recording", null],
  ])("falls back to the static declaration when %s", async (_, resolve) => {
    const hover = await hoverWith(resolve);
    const [content] = hover?.contents ?? [];
    expect(content?.value).toContain("```c\nint counter\n```");
    expect(content?.value).toContain("global");
    expect(staticHoverAt).toHaveBeenCalledTimes(1);
  });
});
