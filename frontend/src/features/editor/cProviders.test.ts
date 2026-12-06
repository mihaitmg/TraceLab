import * as monaco from "monaco-editor/editor/editor.api";
import { afterAll, describe, expect, it, vi } from "vitest";
import { withCursor } from "../../test/cursor";
import type { CandidateKind } from "./intellisense/completions";
import { libcSymbol } from "./intellisense/libcCatalog";
import {
  COMPLETION_TRIGGERS,
  completionItemKind,
  createCompletionProvider,
  createSignatureHelpProvider,
  SIGNATURE_RETRIGGERS,
  SIGNATURE_TRIGGERS,
  type ProviderBinding,
} from "./cProviders";
import { markdownText } from "./markdown";

vi.hoisted(() => {
  // jsdom has no matchMedia; cProviders defines the editor theme through setupMonaco() as soon
  // as it is imported, so the stub must exist before the imports run.
  const query = (media: string): Partial<MediaQueryList> => ({ matches: false, media, addEventListener: () => undefined, removeEventListener: () => undefined });
  vi.stubGlobal("matchMedia", query);
});

const FIXTURE = [
  "#include <stdio.h>",
  "#include <stdlib.h>",
  "#define CAP 8",
  "#define MAX(a, b) ((a) > (b) ? (a) : (b))",
  "typedef struct DNode { int data; struct DNode *prev, *next; } DNode;",
  "enum Color { RED, GREEN };",
  "int counter = 0;",
  "static int twice(int x) { return x * 2; }",
  "int main(void) {",
  "    DNode *head = NULL;",
  "    int total = 0;",
  "    @@",
  "}",
].join("\n");

const token = new monaco.CancellationTokenSource().token;
const models: monaco.editor.ITextModel[] = [];

function modelAt(probe: string) {
  const { code, line, column } = withCursor(probe.includes("\n") || probe.startsWith("#") ? probe : FIXTURE.replace("@@", probe));
  const model = monaco.editor.createModel(code, "c");
  models.push(model);
  return { model, position: new monaco.Position(line, column) };
}

const binding = (model: monaco.editor.ITextModel, readOnly = false): ProviderBinding => ({
  owns: (m) => m === model,
  readOnly: () => readOnly,
  file: () => "t.c",
});

async function complete(probe: string, triggerCharacter?: string, readOnly = false, foreign = false) {
  const { model, position } = modelAt(probe);
  const provider = createCompletionProvider(foreign ? binding(monaco.editor.createModel("", "c")) : binding(model, readOnly));
  const context: monaco.languages.CompletionContext =
    triggerCharacter === undefined
      ? { triggerKind: monaco.languages.CompletionTriggerKind.Invoke }
      : { triggerKind: monaco.languages.CompletionTriggerKind.TriggerCharacter, triggerCharacter };
  return { list: await provider.provideCompletionItems(model, position, context, token), position };
}

async function signature(probe: string, readOnly = false) {
  const { model, position } = modelAt(probe);
  const context: monaco.languages.SignatureHelpContext = {
    triggerKind: monaco.languages.SignatureHelpTriggerKind.TriggerCharacter,
    triggerCharacter: ",",
    isRetrigger: false,
  };
  return createSignatureHelpProvider(binding(model, readOnly)).provideSignatureHelp(model, position, token, context);
}

describe("C providers", () => {
  afterAll(() => {
    for (const model of models) model.dispose();
    vi.unstubAllGlobals();
  });

  it("completes members with a range that starts at the caret", async () => {
    const { list, position } = await complete("head->‸", ">");
    const items = list?.suggestions ?? [];
    expect(items.map((i) => i.label)).toEqual(["data", "prev", "next"]);
    expect(items.every((i) => i.kind === monaco.languages.CompletionItemKind.Field)).toBe(true);
    const range = items[0]?.range as monaco.IRange;
    expect(range).toEqual({ startLineNumber: position.lineNumber, startColumn: position.column, endLineNumber: position.lineNumber, endColumn: position.column });
    expect(items[0]).toMatchObject({ detail: "int", sortText: "0000" });
    expect(items[0]).not.toHaveProperty("filterText");
    expect(items[0]).not.toHaveProperty("insertTextRules");
    expect(items[0]).not.toHaveProperty("command");
  });

  it("inserts the #include snippet and retriggers suggestions", async () => {
    const { list } = await complete("#inc‸", "#");
    const include = list?.suggestions.find((i) => i.label === "#include");
    expect(include).toMatchObject({
      insertText: "include <$0>",
      insertTextRules: monaco.languages.CompletionItemInsertTextRule.InsertAsSnippet,
      filterText: "include",
      command: { id: "editor.action.triggerSuggest", title: "" },
    });
  });

  it("hands libc documentation to Monaco as escaped markdown", async () => {
    const { list } = await complete("‸");
    const documentation = (label: string) => (list?.suggestions.find((i) => i.label === label)?.documentation as monaco.IMarkdownString | undefined)?.value;
    const time = documentation("time");
    expect(time).toBe(`${markdownText(libcSymbol("time")!.doc)}\n\n${markdownText("Requires #include <time.h>.")}`);
    expect(time).toContain("\\*timer");
    expect(time).toContain("Requires \\#include \\<time\\.h\\>\\.");
    expect(time).not.toMatch(/(^|[^\\])[<>*]/);
    const rand = documentation("rand");
    expect(rand).toBe(markdownText(libcSymbol("rand")!.doc));
    expect(rand).toContain("\\[0, RAND\\_MAX\\]");
  });

  it("returns nothing for read-only or foreign models", async () => {
    expect((await complete("head->‸", ">", true)).list).toEqual({ suggestions: [] });
    expect((await complete("head->‸", ">", false, true)).list).toEqual({ suggestions: [] });
  });

  it("provides signature help with parameter offsets", async () => {
    const result = await signature("memcpy(a, ‸");
    expect(result?.value.activeParameter).toBe(1);
    expect(result?.value.activeSignature).toBe(0);
    const sig = result?.value.signatures[0];
    const label = sig?.label ?? "";
    const start = label.indexOf("const void *src");
    expect(sig?.parameters[1]?.label).toEqual([start, start + "const void *src".length]);
    expect((sig?.documentation as monaco.IMarkdownString | undefined)?.value).toBe(markdownText("Copies n bytes; the regions must not overlap."));
    expect(() => result?.dispose()).not.toThrow();
    expect(await signature("memcpy(a, ‸", true)).toBeNull();
  });

  it("hands macro documentation to Monaco as a C code block", async () => {
    const result = await signature(FIXTURE.replace("#define CAP 8", "#define CUBE(x) ((x)*(x)*(x))").replace("@@", "CUBE(‸"));
    const documentation = result?.value.signatures[0]?.documentation as monaco.IMarkdownString | undefined;
    expect(documentation?.value).toBe("```c\n#define CUBE(x) ((x)*(x)*(x))\n```");
  });

  it("declares the D4 trigger characters", () => {
    expect(COMPLETION_TRIGGERS).toEqual([".", ">", "#", "<"]);
    expect(SIGNATURE_TRIGGERS).toEqual(["(", ","]);
    expect(SIGNATURE_RETRIGGERS).toEqual([","]);
  });

  it("maps every candidate kind", () => {
    const K = monaco.languages.CompletionItemKind;
    const table: Record<CandidateKind, monaco.languages.CompletionItemKind> = {
      local: K.Variable,
      parameter: K.Variable,
      global: K.Variable,
      field: K.Field,
      function: K.Function,
      libcFunction: K.Function,
      struct: K.Struct,
      union: K.Struct,
      enum: K.Enum,
      enumConstant: K.EnumMember,
      typedef: K.TypeParameter,
      libcType: K.TypeParameter,
      macro: K.Constant,
      libcConstant: K.Constant,
      keyword: K.Keyword,
      directive: K.Keyword,
      snippet: K.Snippet,
      header: K.File,
    };
    for (const [kind, expected] of Object.entries(table)) expect(completionItemKind(kind as CandidateKind), kind).toBe(expected);
  });
});
