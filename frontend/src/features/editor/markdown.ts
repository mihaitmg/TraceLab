/** Escape Markdown so program text (Valgrind messages) renders literally in Monaco hovers. */
export function markdownText(text: string): string {
  return text.replace(/([\\`*_{}[\]()#+\-.!|<>])/g, "\\$1");
}
