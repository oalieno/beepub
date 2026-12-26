import { beforeAll, describe, expect, it, vi } from "vitest";
import { quoteContext } from "./anchor";
import { around, PageText } from "./page-text";

/**
 * There is no DOM here: a page is a few objects that answer what is asked
 * of its document (paragraphs with one text node each, and ranges).
 */
class FakeText {
  readonly nodeType = 3;
  readonly parentNode = null;
  constructor(
    readonly data: string,
    readonly order: number,
  ) {}
  get textContent() {
    return this.data;
  }
  get nodeValue() {
    return this.data;
  }
}

class FakeRange {
  startContainer!: FakeText;
  startOffset = 0;
  endContainer!: FakeText;
  endOffset = 0;
  constructor(readonly texts: FakeText[]) {}
  get collapsed() {
    return (
      this.startContainer === this.endContainer &&
      this.startOffset === this.endOffset
    );
  }
  setStart(node: FakeText, offset: number) {
    [this.startContainer, this.startOffset] = [node, offset];
    this.endContainer ??= node;
    if (this.comparePoint(this.endContainer, this.endOffset) < 0)
      this.collapse(true);
  }
  setEnd(node: FakeText, offset: number) {
    [this.endContainer, this.endOffset] = [node, offset];
  }
  collapse(_toStart: boolean) {
    this.setEnd(this.startContainer, this.startOffset);
  }
  comparePoint(node: FakeText, offset: number) {
    const from = [this.startContainer.order, this.startOffset];
    const to = [this.endContainer.order, this.endOffset];
    const before = (a: number[], b: number[]) =>
      a[0] < b[0] || (a[0] === b[0] && a[1] < b[1]);
    if (before([node.order, offset], from)) return -1;
    return before(to, [node.order, offset]) ? 1 : 0;
  }
  intersectsNode(node: FakeText) {
    return (
      node.order >= this.startContainer.order &&
      node.order <= this.endContainer.order
    );
  }
  cloneRange() {
    return Object.assign(new FakeRange(this.texts), this);
  }
  toString() {
    return this.texts
      .filter((text) => this.intersectsNode(text))
      .map((text) =>
        text.data.slice(
          text === this.startContainer ? this.startOffset : 0,
          text === this.endContainer ? this.endOffset : undefined,
        ),
      )
      .join("\n");
  }
}

function page(...paragraphs: { text: string; at?: string }[]): PageText {
  return linked([], ...paragraphs);
}

/** A page with links, each given by its attributes. */
function linked(
  links: Record<string, string>[],
  ...paragraphs: { text: string; at?: string }[]
): PageText {
  const texts = paragraphs.map(({ text }, i) => new FakeText(text, i));
  return new PageText({
    getElementsByTagName: (name: string) =>
      name === "a"
        ? links.map((link) => ({
            getAttribute: (key: string) => link[key] ?? null,
          }))
        : paragraphs.map(({ at }, i) => ({
            firstChild: texts[i],
            getAttribute: () => at ?? null,
          })),
    createRange: () => new FakeRange(texts),
  } as unknown as Document);
}

/** A segment of `data-at` whose characters are `step` points long each. */
function run(
  offset: number,
  [x, y]: [number, number],
  count: number,
  { way = "r", step = 6, thick = 12 } = {},
) {
  const [w, h] = /[rl]/.test(way)
    ? [count * step, thick]
    : [thick, count * step];
  const box = [x, y, w, h].map((n) => Math.round(n * 10));
  return [offset, ...box, way, ...Array(count).fill(step * 10)].join(" ");
}

beforeAll(() => {
  vi.stubGlobal("Node", { TEXT_NODE: 3 });
});

const select = (
  text: PageText,
  from: [number, number],
  to: [number, number],
) => {
  const [a, b] = [from, to].map(([x, y]) => text.placeNear({ x, y })!);
  return String(text.range(a, b));
};

// Two lines of one paragraph, the space between them of no width, and a
// paragraph below.
const PROSE = [
  {
    text: "The heron waits, then flies.",
    at: `${run(0, [50, 100], 16)} 0;${run(17, [50, 114], 11)}`,
  },
  { text: "Low tide.", at: run(0, [50, 150], 9) },
];

describe("what is at a point", () => {
  const prose = page(...PROSE);

  it("finds the whole word", () => {
    expect(String(prose.wordAt({ x: 50 + 5 * 6 + 2, y: 106 }))).toBe("heron");
    expect(String(prose.wordAt({ x: 51, y: 120 }))).toBe("then");
    expect(String(prose.wordAt({ x: 101, y: 156 }))).toBe(".");
  });

  it("finds none on a space or on blank paper", () => {
    expect(prose.wordAt({ x: 50 + 3 * 6 + 3, y: 106 })).toBeNull();
    expect(prose.wordAt({ x: 300, y: 106 })).toBeNull();
    expect(prose.isText({ x: 60, y: 140 })).toBe(false);
    expect(prose.isText({ x: 40, y: 106 })).toBe(false);
  });

  it("allows for a pointer that is a little off", () => {
    expect(prose.isText({ x: 45, y: 106 }, 6)).toBe(true);
    expect(String(prose.wordAt({ x: 45, y: 95 }, 6))).toBe("The");
  });

  it("counts the space between two lines as text", () => {
    expect(prose.isText({ x: 60, y: 113 })).toBe(true);
  });

  it("takes one character of a script without spaces, in one unit or two", () => {
    const cjk = page({
      text: "潮𠮷汐",
      at: "0 500 1000 360 120 r 120 120 0 120",
    });
    expect(String(cjk.wordAt({ x: 52, y: 106 }))).toBe("潮");
    expect(String(cjk.wordAt({ x: 65, y: 106 }))).toBe("𠮷");
    expect(String(cjk.wordAt({ x: 76, y: 106 }))).toBe("汐");
  });

  it("goes by the nearer line where two boxes overlap", () => {
    const tight = page({
      text: "aaa bbb",
      at: `${run(0, [50, 100], 3, { thick: 20 })} 0;${run(4, [50, 112], 3, { thick: 20 })}`,
    });
    expect(String(tight.wordAt({ x: 52, y: 115 }))).toBe("aaa");
    expect(String(tight.wordAt({ x: 52, y: 118 }))).toBe("bbb");
  });
});

describe("drawing a selection out", () => {
  const prose = page(...PROSE);

  it("ends between the characters nearest to the pointer", () => {
    expect(select(prose, [51, 106], [50 + 9 * 6 - 1, 106])).toBe("The heron");
    expect(select(prose, [51, 106], [50 + 8 * 6 + 2, 106])).toBe("The hero");
  });

  it("goes either way, over lines and paragraphs", () => {
    expect(select(prose, [50 + 4 * 6, 106], [50 + 4 * 6, 120])).toBe(
      "heron waits, then",
    );
    expect(select(prose, [50 + 4 * 6, 120], [50 + 4 * 6, 106])).toBe(
      "heron waits, then",
    );
    expect(select(prose, [50 + 5 * 6, 120], [50 + 3 * 6, 156])).toBe(
      "flies.\nLow",
    );
  });

  it("takes a short line to its end from anywhere beside it", () => {
    expect(select(prose, [50, 120], [400, 121])).toBe("then flies.");
    expect(select(prose, [50, 120], [140, 300])).toBe("then flies.\nLow tide.");
  });

  // Two columns under a heading; the second is the shorter.
  const columns = page(
    { text: "HEADING", at: run(0, [50, 50], 7) },
    {
      text: "aaaaaaaaaabbbbbbbbbbcccccccccc",
      at: [0, 10, 20].map((n, i) => run(n, [50, 100 + 14 * i], 10)).join(";"),
    },
    {
      text: "ddddddddddeeeeeeeeee",
      at: [0, 10].map((n, i) => run(n, [50, 160 + 14 * i], 10)).join(";"),
    },
    {
      text: "ffffffffffgggggggggg",
      at: [0, 10].map((n, i) => run(n, [130, 100 + 14 * i], 10)).join(";"),
    },
  );

  it("stays in the column the pointer is in", () => {
    expect(select(columns, [130, 106], [160, 120])).toBe("ffffffffffggggg");
    // Beside the left column's lines, below the right one's.
    expect(select(columns, [130, 106], [160, 170])).toMatch(/^f+g+$/);
    // In the gutter, by either side of its middle.
    expect(select(columns, [50, 106], [116, 106])).toBe("aaaaaaaaaa");
    expect(columns.placeNear({ x: 124, y: 106 })!.node.data[0]).toBe("f");
  });

  it("follows a paragraph into the next column", () => {
    const across = page({
      text: "aaaaaaaaaabbbbbbbbbb",
      at: `${run(0, [50, 400], 10)};${run(10, [130, 100], 10)}`,
    });
    expect(select(across, [50, 406], [190, 106])).toBe("aaaaaaaaaabbbbbbbbbb");
    expect(select(across, [50, 406], [100, 380])).toBe("aaaaaaaa");
  });

  it("knows a line that is given in parts for one line", () => {
    const parts = page({
      text: "broken here and on below",
      at: `${run(0, [50, 100], 6)};${run(6, [86, 100], 10)};${run(16, [50, 114], 8)}`,
    });
    expect(select(parts, [50, 106], [300, 106])).toBe("broken here and ");
    expect(select(parts, [50, 106], [86 + 30, 107])).toBe("broken here");
    expect(select(parts, [50, 106], [300, 120])).toBe(
      "broken here and on below",
    );
  });

  it("keeps a character's parts together", () => {
    const accents = page({
      text: "ae\u0301i",
      at: "0 500 1000 180 120 r 60 60 0 60",
    });
    expect(select(accents, [50, 106], [61.5, 106])).toBe("ae\u0301");
  });
});

describe("where a range is", () => {
  const boxes = (
    text: PageText,
    from: [number, number],
    to: [number, number],
  ) => {
    const [a, b] = [from, to].map(([x, y]) => text.placeNear({ x, y })!);
    return text
      .pieces(text.range(a, b))
      .map((p) => [p.x, p.y, p.width, p.height, p.vertical]);
  };

  it("is one piece for every line", () => {
    expect(boxes(page(...PROSE), [50 + 4 * 6, 106], [50 + 3 * 6, 156])).toEqual(
      [
        [74, 100, 72, 12, false],
        [50, 114, 66, 12, false],
        [50, 150, 18, 12, false],
      ],
    );
  });

  it("is one piece for a line given in parts, but not over a gutter", () => {
    const parts = page({
      text: "broken on, next col",
      at: `${run(0, [50, 100], 6)};${run(6, [88, 101], 5)};${run(11, [150, 100], 8)}`,
    });
    expect(boxes(parts, [50, 106], [300, 106])).toEqual([
      [50, 100, 68, 13, false],
      [150, 100, 48, 12, false],
    ]);
  });

  it("is right for text that runs down, left and up", () => {
    // Two vertical lines, from the right.
    const vertical = page({
      text: "一二三四五六",
      at: `${run(0, [300, 80], 3, { way: "d", step: 12 })};${run(3, [282, 80], 3, { way: "d", step: 12 })}`,
    });
    expect(String(vertical.wordAt({ x: 306, y: 98 }))).toBe("二");
    expect(select(vertical, [306, 92], [288, 103])).toBe("二三四五");
    expect(select(vertical, [306, 92], [306, 400])).toBe("二三");
    expect(boxes(vertical, [306, 92], [288, 103])).toEqual([
      [300, 92, 12, 24, true],
      [282, 80, 12, 24, true],
    ]);

    const left = page({ text: "שלום", at: run(0, [100, 50], 4, { way: "l" }) });
    expect(select(left, [123, 55], [111, 55])).toBe("של");
    expect(boxes(left, [123, 55], [111, 55])).toEqual([
      [112, 50, 12, 12, false],
    ]);

    const up = page({ text: "Axis", at: run(0, [20, 300], 4, { way: "u" }) });
    expect(String(up.wordAt({ x: 25, y: 310 }))).toBe("Axis");
    expect(boxes(up, [25, 324], [25, 311])).toEqual([[20, 312, 12, 12, true]]);
  });

  it("is boxed as a whole", () => {
    const text = page(...PROSE);
    const range = text.range(
      text.placeNear({ x: 74, y: 106 })!,
      text.placeNear({ x: 68, y: 156 })!,
    );
    expect(around(text.pieces(range))).toEqual({
      x: 50,
      y: 100,
      width: 96,
      height: 62,
    });
    expect(around([])).toBeNull();
  });
});

describe("a page whose text has no places", () => {
  it("has nothing to point at", () => {
    for (const at of [undefined, "", "nonsense", "0 1 2 3 4 r x y"]) {
      const text = page({ text: "Somewhere", at });
      expect(text.isText({ x: 1, y: 1 }, 1000)).toBe(false);
      expect(text.wordAt({ x: 1, y: 1 }, 1000)).toBeNull();
      expect(text.placeNear({ x: 1, y: 1 })).toBeNull();
    }
    expect(page().placeNear({ x: 1, y: 1 })).toBeNull();
  });
});

describe("the text around a range", () => {
  it("is what its paragraph has before and after it", () => {
    const word = page(...PROSE).wordAt({ x: 82, y: 106 })!;
    expect(quoteContext(word)).toEqual({
      prefix: "The ",
      suffix: " waits, then flies.",
    });
  });
});

describe("links", () => {
  const text = linked(
    [
      {
        href: "page-0092.xhtml",
        "data-at": "100 200 50 120;600 200 50 120",
        "data-to": "480 1000",
      },
      { href: "https://lamps.example/", "data-at": "200 200 50 120" },
      { href: "page-0007.xhtml", "data-at": "100 900 50 120" },
      { href: "javascript:alert(1)", "data-at": "300 200 50 120" },
      { href: "page-0001.xhtml", "data-at": "300 300 50" },
    ],
    { text: "Above", at: run(0, [48, 80], 5) },
    { text: "7. The lamp", at: run(0, [48, 102], 11) },
    { text: "Beside", at: run(0, [300, 101], 6) },
  );

  it("are found by any of their parts, the nearest first", () => {
    const first = text.linkAt({ x: 12, y: 25 })!;
    expect(first).toMatchObject({ page: 91, url: null, to: { x: 48, y: 100 } });
    expect(text.linkAt({ x: 62, y: 25 })).toBe(first);
    expect(text.linkAt({ x: 17, y: 25 }, 5)).toBe(first);
    expect(text.linkAt({ x: 19, y: 25 }, 5)?.url).toBe(
      "https://lamps.example/",
    );
    expect(text.linkAt({ x: 12, y: 95 })).toMatchObject({ page: 6, to: null });
  });

  it("are none where there is none, or where it is not one to follow", () => {
    expect(text.linkAt({ x: 12, y: 60 }, 5)).toBeNull();
    expect(text.linkAt({ x: 32, y: 25 }, 2)).toBeNull();
  });

  it("mean the line that begins at the point they lead to", () => {
    expect(String(text.lineFrom({ x: 48, y: 100 }))).toBe("7. The lamp");
    expect(String(text.lineFrom({ x: 300, y: 100 }))).toBe("Beside");
    expect(text.lineFrom({ x: 48, y: 200 })).toBeNull();
  });
});
