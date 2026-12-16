import { describe, expect, it } from "vitest";
import { fullReport, hostileReport } from "../testing/reports";
import { escapeLatex } from "./escape";
import { renderLatex } from "./latex";

/** The document with every listing body removed (bodies are verbatim by design). */
function outsideListings(tex: string): string {
  return tex.replace(/\\begin\{lstlisting\}(\[[^\n]*\])?\n[\s\S]*?\n\\end\{lstlisting\}/g, "\\begin{lstlisting}\\end{lstlisting}");
}

function checkEnvironments(tex: string): void {
  const stack: string[] = [];
  for (const m of outsideListings(tex).matchAll(/\\(begin|end)\{([^}]+)\}/g)) {
    const [, kind, name] = m;
    if (kind === "begin") stack.push(name ?? "");
    else expect(stack.pop()).toBe(name);
  }
  expect(stack).toEqual([]);
}

describe("renderLatex", () => {
  const tex = renderLatex(fullReport());
  const hostile = renderLatex(hostileReport());

  it("is a complete article with the publication packages", () => {
    expect(tex.startsWith("\\documentclass")).toBe(true);
    for (const pkg of ["booktabs", "longtable", "listings", "xcolor", "hyperref", "lmodern"]) expect(tex).toContain(`{${pkg}}`);
    expect(tex).toContain("\\usepackage[T1]{fontenc}");
    expect(tex).toContain("\\toprule");
    expect(tex.trimEnd().endsWith("\\end{document}")).toBe(true);
  });

  it("balances every environment", () => {
    checkEnvironments(tex);
    checkEnvironments(hostile);
  });

  it("cannot be closed early by a hostile listing", () => {
    const listings = (hostile.match(/\\begin\{lstlisting\}/g) ?? []).length;
    expect(listings).toBeGreaterThan(0);
    expect((hostile.match(/\\end\{lstlisting\}/g) ?? []).length).toBe(listings);
  });

  it("escapes every special character outside listings and macro definitions", () => {
    const body = outsideListings(hostile)
      .split("\n")
      .filter((line) => !line.startsWith("\\newcommand") && !line.startsWith("\\lstset") && !line.startsWith("%"))
      .join("\n");
    // Strip legitimate escapes and commands, then nothing special may remain unescaped.
    const stripped = body.replace(/\\[%&#_$]/g, "").replace(/\\[A-Za-z]+/g, "");
    expect(stripped).not.toMatch(/[%#_]/);
    expect(body).toContain(escapeLatex("100% & $x_{1}^#~"));
    expect(hostile).toContain("[U+00E9]");
  });

  it("defines summary macros with letter-only names", () => {
    const names = [...tex.matchAll(/\\newcommand\{(\\[^}]+)\}/g)].map((m) => m[1] ?? "");
    expect(names.length).toBeGreaterThanOrEqual(10);
    for (const name of names) expect(name).toMatch(/^\\tl[A-Za-z]+$/);
    expect(tex).toContain("\\newcommand{\\tlTotalIr}{1,000}");
    expect(tex).toContain("I1 miss rate (Simulated)");
  });

  it("uses typographic dashes instead of code points", () => {
    expect(tex).toContain("TraceLab analysis report --- main.c");
    expect(tex).not.toContain("[U+2014]");
  });
});

describe("renderLatex cells", () => {
  it("never puts a paragraph break inside a table cell", () => {
    const tex = renderLatex(hostileReport());
    const tables = outsideListings(tex).match(/\\begin\{(?:tabular|longtable)\}[\s\S]*?\\end\{(?:tabular|longtable)\}/g) ?? [];
    expect(tables.length).toBeGreaterThan(0);
    for (const t of tables) expect(t).not.toMatch(/\n\s*\n/);
  });
});

describe("renderLatex review fixes", () => {
  it("keeps a row starting with [ or * from being read as \\\\[dimen] or \\\\*", () => {
    const data = fullReport();
    if (data.profile) data.profile.functions = data.profile.functions.map((f, i) => (i === 0 ? { ...f, name: "[x]" } : i === 1 ? { ...f, name: "*y" } : f));
    const tex = renderLatex(data);
    expect(tex).toContain("{}{[}x{]} &");
    expect(tex).toContain("{}*y &");
  });

  it("never lets a CR end a heading's paragraph", () => {
    const data = fullReport();
    if (data.audit?.findings[0]) data.audit.findings[0] = { ...data.audit.findings[0], file: "a\r\rb.c" };
    expect(renderLatex(data)).not.toMatch(/\\subsection\{[^}]*\r/);
  });

  it("keeps the title, author and date on one line each", () => {
    const report = fullReport();
    const tex = renderLatex({ ...report, meta: { ...report.meta, sourceName: "odd\n\nname.c", tracelabVersion: "0.1\r\n\r\n0", generatedAt: "2026\n\n12" } });
    expect(tex).toMatch(/^\\title\{[^\r\n]* odd name\.c\}$/m);
    expect(tex).toMatch(/^\\author\{TraceLab 0\.1 0\}$/m);
    expect(tex).toMatch(/^\\date\{2026 12\}$/m);
  });

  it("notes that the miss-rate macros are simulated", () => {
    expect(renderLatex(fullReport())).toMatch(/^%.*\\tlIOneMiss.*Simulated/m);
  });
});

describe("renderLatex long audit tables", () => {
  it("lets the findings and allocation-site tables break across pages", () => {
    const tex = renderLatex(fullReport());
    for (const caption of ["Findings", "Allocation sites"]) {
      const start = tex.indexOf(`\\textbf{${caption}}`);
      expect(start).toBeGreaterThan(-1);
      expect(tex.slice(start, start + 200)).toMatch(/\\begin\{longtable\}/);
    }
  });
});
