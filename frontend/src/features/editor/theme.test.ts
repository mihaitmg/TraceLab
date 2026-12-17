import * as monaco from "monaco-editor/editor/editor.api";
import { language } from "monaco-editor/languages/definitions/cpp/cpp.js";
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";
import { EDITOR_THEME_COLORS, EDITOR_THEME_RULES } from "./theme";

/**
 * The foreground the theme gives a token type, resolved the way Monaco resolves it: the
 * longest rule whose token equals the type or is a whole-segment prefix of it wins.
 */
function themeForegroundFor(tokenType: string): string | null {
  let best: monaco.editor.ITokenThemeRule | null = null;
  for (const rule of EDITOR_THEME_RULES) {
    if (rule.foreground === undefined) continue;
    const matches = tokenType === rule.token || tokenType.startsWith(`${rule.token}.`);
    if (matches && (best === null || rule.token.length > best.token.length)) best = rule;
  }
  return best?.foreground ?? null;
}

const SAMPLE = `#include <stdio.h>
#define CAP 8
/** doc */
struct Node { int key; struct Node *next; };
int main(void) {
    char c = '{'; // note
    double x = 0.5f + 0x1F;
    if (c != '\\n') { x -= 1; }
    return (int)x;
}`;

describe("editor theme", () => {
  beforeAll(() => {
    // jsdom has no matchMedia; Monaco's theme service queries it once a language is registered.
    const query = (media: string): Partial<MediaQueryList> => ({ matches: false, media, addEventListener: () => undefined, removeEventListener: () => undefined });
    vi.stubGlobal("matchMedia", query);
  });

  afterAll(() => {
    vi.unstubAllGlobals();
  });

  it("gives every token class of the C grammar an explicit colour", () => {
    monaco.languages.register({ id: "tl-c-probe" });
    monaco.languages.setMonarchTokensProvider("tl-c-probe", language);
    const types = new Set(
      monaco.editor
        .tokenize(SAMPLE, "tl-c-probe")
        .flat()
        .map((t) => t.type),
    );
    const meaningful = [...types].filter((t) => t !== "" && t !== ".cpp");
    expect(meaningful.length).toBeGreaterThan(10);
    expect(meaningful.filter((t) => themeForegroundFor(t) === null)).toEqual([]);
  });

  it("separates directives, types, control keywords, punctuation and identifiers", () => {
    expect(themeForegroundFor("keyword.directive.include.cpp")).toBe("f472b6");
    expect(themeForegroundFor("keyword.directive.cpp")).toBe("f472b6");
    expect(themeForegroundFor("string.include.identifier.cpp")).toBe("f9a8d4");
    expect(themeForegroundFor("keyword.int.cpp")).toBe("c4b5fd");
    expect(themeForegroundFor("keyword.struct.cpp")).toBe("c4b5fd");
    expect(themeForegroundFor("keyword.if.cpp")).toBe("7dd3fc");
    expect(themeForegroundFor("delimiter.cpp")).toBe("94a3b8");
    expect(themeForegroundFor("delimiter.parenthesis.cpp")).toBe("cbd5e1");
    expect(themeForegroundFor("identifier.cpp")).toBe("e2e8f0");
    expect(themeForegroundFor("string.escape.cpp")).toBe("fcd34d");
    expect(EDITOR_THEME_RULES.some((r) => r.token === "type")).toBe(false); // the grammar never emits it
  });

  it("matches whole dot segments only, as Monaco does", () => {
    expect(themeForegroundFor("keywordish.cpp")).toBeNull();
    expect(themeForegroundFor("comment.doc.cpp")).toBe("7c8aa5");
    expect(themeForegroundFor("comment.cpp")).toBe("64748b");
  });

  it("styles the suggest and hover widgets", () => {
    const widgetColors = [
      "editorWidget.background",
      "editorWidget.border",
      "editorWidget.foreground",
      "editorSuggestWidget.background",
      "editorSuggestWidget.border",
      "editorSuggestWidget.foreground",
      "editorSuggestWidget.selectedBackground",
      "editorSuggestWidget.selectedForeground",
      "editorSuggestWidget.selectedIconForeground",
      "editorSuggestWidget.highlightForeground",
      "editorSuggestWidget.focusHighlightForeground",
      "editorSuggestWidgetStatus.foreground",
      "editorHoverWidget.background",
      "editorHoverWidget.border",
      "editorHoverWidget.foreground",
      "editorHoverWidget.highlightForeground",
      "editorHoverWidget.statusBarBackground",
    ];
    for (const id of widgetColors) expect(EDITOR_THEME_COLORS[id], id).toMatch(/^#[0-9a-f]{6}$/);
    expect(EDITOR_THEME_COLORS["editorSuggestWidget.selectedBackground"]).toBe(EDITOR_THEME_COLORS["editor.selectionBackground"]);
  });
});
