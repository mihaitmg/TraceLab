import { describe, expect, it } from "vitest";
import { fieldRows } from "./fieldRows";
import { CARD_MIN_HEIGHT, CARD_ROW, CARD_WIDTH, TCACHE_FOOTER, VERTEX_SIZE, cardHeight, cardTag, displayValue, escapeXml, memoryCardSvg, vertexSvg, type MemoryCard } from "./nodeSvg";

function decode(uri: string): string {
  const prefix = "data:image/svg+xml;utf8,";
  expect(uri.startsWith(prefix)).toBe(true);
  return decodeURIComponent(uri.slice(prefix.length));
}

function card(overrides: Partial<MemoryCard> = {}): MemoryCard {
  return { title: "0x…4050f0", typeName: "struct AVLNode", rows: fieldRows({ key: 5, left: "0x405110", right: "NULL" }), tone: "live", dangling: false, ...overrides };
}

describe("memory cards", () => {
  it("draws one row per field and grows with the field count", () => {
    expect(cardHeight(0, "live")).toBe(CARD_MIN_HEIGHT);
    expect(cardHeight(6, "live") - cardHeight(5, "live")).toBe(CARD_ROW);
    expect(cardHeight(6, "tcache") - cardHeight(6, "freed")).toBe(TCACHE_FOOTER);
    const image = memoryCardSvg(card());
    expect(image.width).toBe(CARD_WIDTH);
    const svg = decode(image.uri);
    expect(svg.match(/<g>/g)).toHaveLength(3);
    expect(svg).toContain("key:");
    expect(svg).toContain("[AVLNode]");
  });

  it("grounds NULL pointers and abbreviates addresses", () => {
    const svg = decode(memoryCardSvg(card()).uri);
    expect(svg).toContain("⏚ NULL");
    expect(svg).toContain("→ 0x405110");
    expect(displayValue({ key: "p", value: "0x7ffff7dd4a10", kind: "pointer" })).toBe("→ 0x…dd4a10");
    expect(displayValue({ key: "k", value: "x".repeat(40), kind: "text" })).toHaveLength(17);
  });

  it("marks freed blocks with a dashed red border and struck-through values", () => {
    const svg = decode(memoryCardSvg(card({ tone: "freed" })).uri);
    expect(svg).toContain('stroke-dasharray="6,4"');
    expect(svg).toContain("#ef4444");
    expect(svg).toContain("[FREED]");
    expect(svg).toContain('text-decoration="line-through"');
  });

  it("marks tcache-poisoned blocks distinctly from observed frees", () => {
    const svg = decode(memoryCardSvg(card({ tone: "tcache" })).uri);
    expect(svg).toContain("[TCACHE]");
    expect(svg).toContain('stroke-dasharray="2,3"');
    expect(svg).toContain("allocator metadata");
    expect(svg).not.toContain("[FREED]");
  });

  it("adds a warning glyph only to dangling blocks", () => {
    expect(decode(memoryCardSvg(card({ tone: "freed", dangling: true })).uri)).toContain("#f59e0b");
    expect(decode(memoryCardSvg(card({ tone: "freed" })).uri)).not.toContain("#f59e0b");
  });

  it("escapes field text so char literals cannot break the markup", () => {
    const svg = decode(memoryCardSvg(card({ rows: fieldRows({ "lt": "60 '<'", amp: '"a&b"' }) })).uri);
    expect(svg).toContain("60 &apos;&lt;&apos;");
    expect(svg).toContain("&quot;a&amp;b&quot;");
    expect(escapeXml(`<&>"'`)).toBe("&lt;&amp;&gt;&quot;&apos;");
  });

  it("shows a placeholder for blocks without readable fields", () => {
    expect(decode(memoryCardSvg(card({ rows: [] })).uri)).toContain("(no readable fields)");
  });

  it("tags cards by state, falling back to the struct type", () => {
    expect(cardTag({ tone: "pointed", typeName: "const struct Node" })).toBe("Node");
    expect(cardTag({ tone: "retained", typeName: "" })).toBe("struct");
    expect(cardTag({ tone: "freed", typeName: "struct Node" })).toBe("FREED");
  });
});

describe("leaked cards", () => {
  it("leaked nodes render the leaked palette and LEAKED tag", () => {
    const svg = decode(memoryCardSvg(card({ tone: "leaked" })).uri);
    expect(svg).toContain("#f97316");
    expect(svg).toContain('stroke-dasharray="1,3"');
    expect(svg).toContain("[LEAKED]");
    expect(cardTag({ tone: "leaked", typeName: "struct Node" })).toBe("LEAKED");
  });

  it("indirect leaks are tagged LEAKED · INDIRECT", () => {
    expect(cardTag({ tone: "leaked", typeName: "struct Node", indirect: true })).toBe("LEAKED · INDIRECT");
    expect(decode(memoryCardSvg(card({ tone: "leaked", indirect: true })).uri)).toContain("[LEAKED · INDIRECT]");
  });
});

describe("vertex cards", () => {
  it("fits the logical vertex footprint and shows the metric", () => {
    const image = vertexSvg({ index: "3", metric: "dist: 9", tone: "pointed" });
    expect(image).toMatchObject({ width: VERTEX_SIZE, height: VERTEX_SIZE });
    const svg = decode(image.uri);
    expect(svg).toContain("Node 3");
    expect(svg).toContain("dist: 9");
    expect(svg).toContain("#f59e0b");
  });

  it("centres the index when there is no metric", () => {
    const svg = decode(vertexSvg({ index: "0", metric: null, tone: "idle" }).uri);
    expect(svg).toContain('y="39"');
    expect(svg).not.toContain("#34d399");
  });
});

describe("data URIs render in every browser", () => {
  const images = [
    memoryCardSvg(card()),
    memoryCardSvg(card({ tone: "freed", dangling: true, rows: fieldRows({ c: "123 '{'", s: '"a, b #1"' }) })),
    memoryCardSvg(card({ tone: "tcache" })),
    vertexSvg({ index: "3", metric: "dist: 9", tone: "pointed" }),
  ];

  it("percent-encodes the markup so colours (#) and quotes cannot end the URI", () => {
    for (const image of images) {
      const payload = image.uri.slice("data:image/svg+xml;utf8,".length);
      expect(payload).not.toMatch(/[#"<>\s]/);
      expect(payload).toContain("%23");
    }
  });

  it("gives the root element explicit pixel width and height (Firefox needs them to rasterize)", () => {
    for (const image of images) {
      const root = /^<svg [^>]*>/.exec(decode(image.uri))?.[0] ?? "";
      expect(root).toContain(`width="${String(image.width)}"`);
      expect(root).toContain(`height="${String(image.height)}"`);
      expect(root).toContain('xmlns="http://www.w3.org/2000/svg"');
    }
  });

  it("uses only literal colours, never CSS variables", () => {
    for (const image of images) expect(decode(image.uri)).not.toContain("var(");
  });

  it("is well-formed standalone SVG for every tone, even with markup characters in the data", () => {
    const hostile = fieldRows({ "a<b": "1 < 2 && 3 > 2", arrow: "p->next", lt: "60 '<'", amp: '"x&y"', apos: "39 '\\''" });
    const markup = { title: "<0x405010&>", typeName: "struct A<B>&C" };
    const tones = ["live", "pointed", "freed", "tcache", "retained", "leaked"] as const;
    const parse = (image: { uri: string; width: number; height: number }): string => {
      const doc = new DOMParser().parseFromString(decode(image.uri), "image/svg+xml");
      expect(doc.getElementsByTagName("parsererror")).toHaveLength(0);
      const root = doc.documentElement;
      expect(root.namespaceURI).toBe("http://www.w3.org/2000/svg");
      expect(root.localName).toBe("svg");
      expect(root.getElementsByTagName("foreignObject")).toHaveLength(0);
      expect(Number(root.getAttribute("width"))).toBe(image.width);
      expect(Number(root.getAttribute("height"))).toBe(image.height);
      return root.textContent;
    };

    const cards = [
      ...tones.map((tone) => memoryCardSvg(card({ ...markup, tone, rows: hostile }))),
      memoryCardSvg(card({ ...markup, tone: "freed", dangling: true, rows: hostile })),
    ];
    for (const image of cards) {
      // The text round-trips unescaped: nothing was dropped, split or swallowed as markup.
      const text = parse(image);
      expect(text).toContain("<0x405010&>");
      expect(text).toContain("a<b:");
      expect(text).toContain("1 < 2 && 3 > 2");
      expect(text).toContain("p->next");
    }
    expect(parse(cards[0] ?? memoryCardSvg(card()))).toContain("[A<B>&C]");
    parse(memoryCardSvg(card({ ...markup, tone: "tcache", dangling: true, rows: [] })));

    const vertex = parse(vertexSvg({ index: "<&>", metric: "d->w<1&'x'", tone: "finite" }));
    expect(vertex).toContain("Node <&>");
    expect(vertex).toContain("d->w<1&'x'");
  });
});
