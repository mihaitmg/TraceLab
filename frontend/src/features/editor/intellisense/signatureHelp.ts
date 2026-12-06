/** Signature help for the call around the caret: user functions, then function-like macros, then libc. */

import { cursorContext } from "../../../lib/cCursor";
import type { MacroDefinition } from "../../../lib/cDirectives";
import { activeCall } from "./callContext";
import { formatSignature } from "./declarations";
import { libcSignature, libcSymbol } from "./libcCatalog";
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
  if (cursorContext(code, line, column).lexical !== "code") return null;
  const index = indexFor(request.file, code);
  const call = activeCall(index.tokens, { line, column });
  if (!call) return null;
  const { callee, argIndex } = call;

  const user = index.functions.find((f) => f.name === callee);
  if (user) {
    const { label, parameters } = formatSignature(user);
    return { label, parameters, activeParameter: user.variadic ? Math.min(argIndex, user.params.length) : argIndex, documentation: null };
  }
  const macro = index.macros.find((m): m is MacroDefinition & { params: string[] } => m.name === callee && m.params !== null);
  if (macro) {
    const { label, parameters } = macroSignature(macro);
    const variadic = macro.params.at(-1) === "...";
    const activeParameter = variadic ? Math.min(argIndex, macro.params.length - 1) : argIndex;
    return { label, parameters, activeParameter, documentation: macro.body === "" ? null : `#define ${label} ${macro.body}` };
  }
  const symbol = libcSymbol(callee);
  const signature = symbol ? libcSignature(symbol) : null;
  if (!symbol || !signature) return null;
  const { label, parameters } = formatSignature(signature);
  return {
    label,
    parameters,
    activeParameter: signature.variadic ? Math.min(argIndex, signature.params.length) : argIndex,
    documentation: symbol.doc,
  };
}
