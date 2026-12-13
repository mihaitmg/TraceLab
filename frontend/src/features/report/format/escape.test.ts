import { describe, expect, it } from "vitest";
import { HOSTILE } from "../testing/reports";
import { csvCell, escapeHtml, escapeLatex, escapeMarkdownCell, escapeMarkdownText, latexListingBody, latexListingDelims, markdownFence } from "./escape";

describe("escapeHtml", () => {
  it("leaves no markup in hostile text", () => {
    const out = escapeHtml(HOSTILE);
    expect(out).not.toContain("<script");
    expect(out).not.toContain("</script");
    expect(out).not.toContain("<img");
    expect(escapeHtml(`a&b"'<>`)).toBe("a&amp;b&quot;&#39;&lt;&gt;");
  });
});

describe("escapeLatex", () => {
  it("escapes every special character, backslash first", () => {
    expect(escapeLatex("100% & $x_1^#~\\")).toBe("100\\% \\& \\$x\\_1\\^{}\\#\\textasciitilde{}\\textbackslash{}");
    expect(escapeLatex("{a}")).toBe("\\{a\\}");
  });

  it("writes non-ASCII as code points pdflatex can always print", () => {
    expect(escapeLatex("éΩ\u0007")).toBe("[U+00E9][U+03A9][U+0007]");
  });

  it("writes the report's own typography as LaTeX commands", () => {
    expect(escapeLatex("a — b – c · d → e")).toBe("a --- b -- c \\textperiodcentered{} d $\\rightarrow$ e");
  });
});

describe("listings", () => {
  it("picks escape delimiters the source does not contain", () => {
    expect(latexListingDelims("int x;")).toEqual(["(*@", "@*)"]);
    expect(latexListingDelims("/* (*@ */")).toEqual(["(*!", "!*)"]);
    const all = "(*@ (*! (*| (*;";
    const [open, close] = latexListingDelims(all);
    expect(all.includes(open) || all.includes(close)).toBe(false);
  });

  it("cannot be closed early by the source", () => {
    const code = "/* \\end{lstlisting} \\input{/etc/passwd} */\nint é;";
    const delims = latexListingDelims(code);
    const body = latexListingBody(code, delims);
    expect(body).not.toContain("\\end{lstlisting}");
    expect(body).toContain("[U+00E9]");
    expect(body).toContain("int ");
  });
});

describe("markdown", () => {
  it("escapes table cells", () => {
    expect(escapeMarkdownCell("a|b\nc")).toBe("a\\|b<br>c");
    expect(escapeMarkdownCell("<img onerror=x>")).not.toContain("<img");
  });

  it("escapes prose", () => {
    expect(escapeMarkdownText("*x* _y_ <b>")).toBe("\\*x\\* \\_y\\_ &lt;b&gt;");
  });

  it("fences code with more backticks than it contains", () => {
    expect(markdownFence("a ```` b")).toBe("`````");
    expect(markdownFence("plain")).toBe("```");
  });
});

describe("csvCell", () => {
  it("quotes per RFC 4180", () => {
    expect(csvCell('"a,b\nc"', false)).toBe('"""a,b\nc"""');
    expect(csvCell("plain", false)).toBe("plain");
    expect(csvCell(null, true)).toBe("");
  });

  it("neutralises formulas in text cells only", () => {
    expect(csvCell("=SUM(A1)", false)).toBe("'=SUM(A1)");
    expect(csvCell("@cmd", false)).toBe("'@cmd");
    expect(csvCell("+1", false)).toBe("'+1");
    expect(csvCell(-3, true)).toBe("-3");
    expect(csvCell(0.125, true)).toBe("0.125");
  });
});

describe("review fixes", () => {
  it("escapes square brackets so a table row cannot start an optional argument", () => {
    expect(escapeLatex("[x]")).toBe("{[}x{]}");
  });

  it("turns a lone CR into a Markdown cell break", () => {
    expect(escapeMarkdownCell("a\rb\r\nc")).toBe("a<br>b<br>c");
  });

  it("neutralises Markdown block syntax and autolinks in prose", () => {
    const out = escapeMarkdownText("see https://evil.example/x and www.evil.com ~~s~~\n---\n- item\n+ x\n1. x\n== y");
    expect(out).not.toContain("https://");
    expect(out).not.toContain("www.evil");
    expect(out).not.toContain("~~");
    expect(out.split("\n").map((l) => l.slice(0, 2))).toEqual(["se", "\\-", "\\-", "\\+", "1\\", "\\="]);
  });

  it("measures very long backtick runs without overflowing the stack", () => {
    expect(markdownFence("`;".repeat(200_000))).toBe("```");
  });
});

describe("markdown cells stay inline", () => {
  it("does not escape block markers inside a table cell", () => {
    expect(escapeMarkdownCell("2.42%")).toBe("2.42%");
    expect(escapeMarkdownCell("-3")).toBe("-3");
    expect(escapeMarkdownCell("https://x")).not.toContain("https://");
  });
});
