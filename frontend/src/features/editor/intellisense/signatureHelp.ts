/**
 * Signature help for the call around the caret: user functions, then function-like macros,
 * then libc. Outside function bodies only macros apply: a `(` there opens the parameter list
 * of a function being declared, never a call.
 */

import { cursorContext } from "../../../lib/cCursor";
import type { MacroDefinition } from "../../../lib/cDirectives";
import { markdownC, markdownText } from "../markdown";
import { activeCall } from "./callContext";
import { formatSignature } from "./declarations";
import { libcSignature, libcSymbol } from "./libcCatalog";
import { functionNamed, inFunctionBody } from "./scope";
import { indexFor } from "./symbolIndex";

export interface SignatureRequest {
  file: string;
  code: string;
  line: number;
  column: number;
  readOnly: boolean;
}

export interface SignatureCandidate {
  label: string;
  /** `[start, end)` offsets of each parameter inside `label`. */
  parameters: [number, number][];
  activeParameter: number;
  /** Markdown: macro definitions as a C code block, libc prose escaped. */
  documentation: string | null;
}

/** `NAME(p1, p2)` with each parameter's offsets. */
function macroSignature(macro: MacroDefinition & { params: string[] }): { label: string; parameters: [number, number][] } {
  let label = `${macro.name}(`;
  const parameters: [number, number][] = [];
  macro.params.forEach((param, k) => {
    if (k > 0) label += ", ";
    parameters.push([label.length, label.length + param.length]);
    label += param;
  });
  return { label: `${label})`, parameters };
}

export function signatureHelpAt(request: SignatureRequest): SignatureCandidate | null {
  const { code, line, column } = request;
  if (request.readOnly) return null;
  if (cursorContext(code, line, column).lexical === "comment") return null;
  const index = indexFor(request.file, code);
  const call = activeCall(index.tokens, { line, column });
  if (!call) return null;
  const { callee, argIndex } = call;
  const inBody = inFunctionBody(call.open, index);

  const user = inBody ? functionNamed(callee, index) : null;
  if (user) {
    const { label, parameters } = formatSignature(user);
    return { label, parameters, activeParameter: user.variadic ? Math.min(argIndex, user.params.length) : argIndex, documentation: null };
  }
  const macro = index.macros.find((m): m is MacroDefinition & { params: string[] } => m.name === callee && m.params !== null);
  if (macro) {
    const { label, parameters } = macroSignature(macro);
    const variadic = macro.params.at(-1) === "...";
    const activeParameter = variadic ? Math.min(argIndex, macro.params.length - 1) : argIndex;
    return { label, parameters, activeParameter, documentation: macro.body === "" ? null : markdownC(`#define ${label} ${macro.body}`) };
  }
  if (!inBody) return null;
  const symbol = libcSymbol(callee);
  const signature = symbol ? libcSignature(symbol) : null;
  if (!symbol || !signature) return null;
  const { label, parameters } = formatSignature(signature);
  return {
    label,
    parameters,
    activeParameter: signature.variadic ? Math.min(argIndex, signature.params.length) : argIndex,
    documentation: markdownText(symbol.doc),
  };
}
