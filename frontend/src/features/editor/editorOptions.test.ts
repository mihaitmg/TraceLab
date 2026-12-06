import { describe, expect, it } from "vitest";
import { editorOptions } from "./editorOptions";

describe("editorOptions", () => {
  it("configures C IntelliSense and keeps the editor's existing options", () => {
    expect(editorOptions(false, "m")).toMatchObject({
      quickSuggestions: { other: "on", comments: "off", strings: "on" },
      suggestOnTriggerCharacters: true,
      parameterHints: { enabled: true, cycle: true },
      wordBasedSuggestions: "off",
      snippetSuggestions: "inline",
      readOnly: false,
      readOnlyMessage: { value: "m" },
      renderLineHighlight: "line",
      glyphMargin: true,
      fixedOverflowWidgets: true,
      tabSize: 4,
    });
  });

  it("hides the line highlight while read-only", () => {
    expect(editorOptions(true, "m")).toMatchObject({ readOnly: true, renderLineHighlight: "none" });
  });
});
