/** Escape Markdown so program text (Valgrind messages) renders literally in Monaco hovers. */
export function markdownText(text: string): string {
  return text.replace(/([\\`*_{}[\]()#+\-.!|<>])/g, "\\$1");
}

/** C source as a fenced code block that renders literally: the fence outlasts any backtick run inside. */
export function markdownC(code: string): string {
  const longest = Math.max(0, ...Array.from(code.matchAll(/`+/g), (m) => m[0].length));
  const ticks = "`".repeat(Math.max(3, longest + 1));
  return `${ticks}c\n${code}\n${ticks}`;
}
