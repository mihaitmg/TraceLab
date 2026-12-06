/**
 * Thin Monaco adapters over the pure C IntelliSense engines: completion items and signature
 * help for the models a binding owns, nothing while the editor is read-only.
 */
import type * as Monaco from "monaco-editor/editor/editor.api";
import { type CandidateKind, completionsAt } from "./intellisense/completions";
import { signatureHelpAt } from "./intellisense/signatureHelp";
import { setupMonaco } from "./monacoSetup";

const monacoApi = setupMonaco();

export interface ProviderBinding {
  owns(model: Monaco.editor.ITextModel): boolean;
  readOnly(): boolean;
  /** The source file name the model holds (indexes are per file). */
  file(): string;
}

export const COMPLETION_TRIGGERS: readonly string[] = [".", ">", "#", "<"];
export const SIGNATURE_TRIGGERS: readonly string[] = ["(", ","];
export const SIGNATURE_RETRIGGERS: readonly string[] = [","];

export function completionItemKind(kind: CandidateKind): Monaco.languages.CompletionItemKind {
  const K = monacoApi.languages.CompletionItemKind;
  switch (kind) {
    case "local":
    case "parameter":
    case "global":
      return K.Variable;
    case "field":
      return K.Field;
    case "function":
    case "libcFunction":
      return K.Function;
    case "struct":
    case "union":
      return K.Struct;
    case "enum":
      return K.Enum;
    case "enumConstant":
      return K.EnumMember;
    case "typedef":
    case "libcType":
      return K.TypeParameter;
    case "macro":
    case "libcConstant":
      return K.Constant;
    case "keyword":
    case "directive":
      return K.Keyword;
    case "snippet":
      return K.Snippet;
    case "header":
      return K.File;
  }
}

export function createCompletionProvider(binding: ProviderBinding): Monaco.languages.CompletionItemProvider {
  return {
    triggerCharacters: [...COMPLETION_TRIGGERS],
    provideCompletionItems: (model, position, context) => {
      if (!binding.owns(model) || binding.readOnly()) return { suggestions: [] };
      const result = completionsAt({
        file: binding.file(),
        code: model.getValue(),
        line: position.lineNumber,
        column: position.column,
        readOnly: false,
        triggerCharacter: context.triggerCharacter ?? null,
      });
      if (!result) return { suggestions: [] };
      const range: Monaco.IRange = {
        startLineNumber: position.lineNumber,
        startColumn: result.replaceFrom,
        endLineNumber: position.lineNumber,
        endColumn: position.column,
      };
      const suggestions = result.candidates.map(
        (c): Monaco.languages.CompletionItem => ({
          label: c.label,
          kind: completionItemKind(c.kind),
          detail: c.detail,
          insertText: c.insertText,
          sortText: c.sortText,
          range,
          ...(c.documentation === null ? {} : { documentation: { value: c.documentation } }),
          ...(c.filterText === null ? {} : { filterText: c.filterText }),
          ...(c.snippet ? { insertTextRules: monacoApi.languages.CompletionItemInsertTextRule.InsertAsSnippet } : {}),
          ...(c.retrigger ? { command: { id: "editor.action.triggerSuggest", title: "" } } : {}),
        }),
      );
      return { suggestions };
    },
  };
}

export function createSignatureHelpProvider(binding: ProviderBinding): Monaco.languages.SignatureHelpProvider {
  return {
    signatureHelpTriggerCharacters: SIGNATURE_TRIGGERS,
    signatureHelpRetriggerCharacters: SIGNATURE_RETRIGGERS,
    provideSignatureHelp: (model, position) => {
      if (!binding.owns(model) || binding.readOnly()) return null;
      const help = signatureHelpAt({
        file: binding.file(),
        code: model.getValue(),
        line: position.lineNumber,
        column: position.column,
        readOnly: false,
      });
      if (!help) return null;
      const signature: Monaco.languages.SignatureInformation = {
        label: help.label,
        parameters: help.parameters.map((label) => ({ label })),
        ...(help.documentation === null ? {} : { documentation: { value: help.documentation } }),
      };
      return {
        value: { signatures: [signature], activeSignature: 0, activeParameter: help.activeParameter },
        dispose: () => undefined,
      };
    },
  };
}
