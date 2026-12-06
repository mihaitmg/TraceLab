/** Registers the C completion and signature-help providers for one editor and its model. */
import { useEffect, useRef } from "react";
import { createCompletionProvider, createSignatureHelpProvider, type ProviderBinding } from "./cProviders";
import { type MonacoEditor, setupMonaco } from "./monacoSetup";

const monacoApi = setupMonaco();

export function useCIntellisense(editor: MonacoEditor | null, file: string): void {
  const fileRef = useRef(file);

  useEffect(() => {
    fileRef.current = file;
  }, [file]);

  useEffect(() => {
    if (!editor) return;
    const binding: ProviderBinding = {
      owns: (model) => model === editor.getModel(),
      readOnly: () => editor.getOption(monacoApi.editor.EditorOption.readOnly),
      file: () => fileRef.current,
    };
    const completion = monacoApi.languages.registerCompletionItemProvider("c", createCompletionProvider(binding));
    const signature = monacoApi.languages.registerSignatureHelpProvider("c", createSignatureHelpProvider(binding));
    return () => {
      completion.dispose();
      signature.dispose();
    };
  }, [editor]);
}
