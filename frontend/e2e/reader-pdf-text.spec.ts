import {
  test,
  expect,
  type APIRequestContext,
  type Page,
} from "@playwright/test";
import { ADMIN_STATE } from "./helpers";
import {
  iphone,
  openComic,
  pagerState,
  resetProgress,
  setPagerSetting,
  simulateApp,
  swipe,
  touchTap,
} from "./ng-helpers";
import { buildPdf, fill, seedPdf, type PdfText } from "./pdf";

/**
 * The text of a PDF: selected by mouse and finger, highlighted, searched.
 * The pages are pictures, so everything is measured against where the PDF
 * puts its words: Courier at 15 points, 9 points a character.
 */

test.use({ storageState: ADMIN_STATE });
test.setTimeout(60_000);

const REGISTER = "Harbour Bell Register";
const SIZE = [420, 595] as const;
const EM = 9;

/** The register's lines, page by page. */
const PAGES: PdfText[][] = [
  [
    { text: "The bell keeper counts every", x: 60, y: 120 },
    { text: "lantern along the quay, then", x: 60, y: 140 },
    { text: "rests until the tide is in.", x: 60, y: 160 },
    { text: "Nobody else hears the bell.", x: 60, y: 260 },
  ],
  // From edge to edge.
  [
    { text: "Quayside notes run from one margin to other", x: 16, y: 280 },
    { text: "and leave the reader nowhere blank to touch", x: 16, y: 300 },
    { text: "between the left edge and the right one now", x: 16, y: 320 },
  ],
  [{ text: "Sideways columns", x: 200, y: 120, down: true }],
  [
    { text: "The fourth entry opens here.", x: 60, y: 80 },
    { text: "A cormorant closes the page.", x: 60, y: 560 },
  ],
  [{ text: "Fifth entry, a lantern again.", x: 60, y: 300 }],
  [{ text: "Sixth entry, the last of all.", x: 60, y: 300 }],
];

const register = () =>
  buildPdf(
    REGISTER,
    PAGES.map((text) => ({ text })),
    [
      { title: "Evening", page: 0 },
      { title: "Morning", page: 3 },
    ],
  );

interface Row {
  id: string;
  cfi_range: string;
  text: string;
  color: string;
  note: string | null;
  section_index: number | null;
  prefix: string | null;
  suffix: string | null;
}
const rows = async (request: APIRequestContext, bookId: string) =>
  (await (
    await request.get(`/api/books/${bookId}/highlights`)
  ).json()) as Row[];

/** The register with no highlights but these, open at its first page. */
async function openRegister(
  page: Page,
  highlights: { page: number; words: string; color?: string }[] = [],
  at = 0,
) {
  const bookId = await seedPdf(page.request, REGISTER, register);
  for (const { id } of await rows(page.request, bookId))
    await page.request.delete(`/api/books/${bookId}/highlights/${id}`);
  for (const { page: index, words, color = "yellow" } of highlights) {
    const created = await page.request.post(`/api/books/${bookId}/highlights`, {
      data: {
        cfi_range: await cfiOf(page.request, bookId, index, words),
        text: words,
        color,
        section_index: index,
      },
    });
    expect(created.ok()).toBeTruthy();
  }
  await resetProgress(page.request, bookId, `epubcfi(/6/${2 * at + 2}!/4)`);
  await openComic(page, bookId);
  return bookId;
}

/** Where words of a page are in the book, by the text the server made of
 *  the PDF. */
async function cfiOf(
  request: APIRequestContext,
  bookId: string,
  index: number,
  words: string,
): Promise<string> {
  const text = await request.get(
    `/api/books/${bookId}/content/OEBPS/v3/text.json`,
  );
  const { pages }: { pages: string[][] } = await text.json();
  const p = pages[index].findIndex((paragraph) => paragraph.includes(words));
  const from = pages[index][p].indexOf(words);
  return `epubcfi(/6/${2 * index + 2}!/4/${2 * p + 2},/1:${from},/1:${from + words.length})`;
}

interface Rect {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

/** Where on the screen a page's picture is. */
function picture(page: Page, index: number) {
  return page
    .locator(`[data-testid="image-pager"] [data-page="${index}"] img`)
    .evaluate((img: HTMLImageElement) => {
      const box = img.getBoundingClientRect();
      const scale = Math.min(
        box.width / img.naturalWidth,
        box.height / img.naturalHeight,
      );
      const [width, height] = [
        img.naturalWidth * scale,
        img.naturalHeight * scale,
      ];
      return {
        x: box.left + (box.width - width) / 2,
        y: box.top + (box.height - height) / 2,
        width,
      };
    });
}

/** Where on the screen words of a page are: their characters' cells, from
 *  the baseline up to the top of a capital. */
async function wordsAt(page: Page, index: number, words: string) {
  const line = PAGES[index].find((l) => l.text.includes(words))!;
  const from = line.text.indexOf(words) * EM;
  const to = from + words.length * EM;
  const { x, y, width } = await picture(page, index);
  const scale = width / SIZE[0];
  const at = (px: number, py: number) => [x + px * scale, y + py * scale];
  const [[left, top], [right, bottom]] = line.down
    ? [at(line.x, line.y + from), at(line.x + EM, line.y + to)]
    : [at(line.x + from, line.y - EM), at(line.x + to, line.y)];
  return {
    left,
    top,
    right,
    bottom,
    scale,
    middle: { x: (left + right) / 2, y: (top + bottom) / 2 },
  };
}

/** What is marked on the pages: every piece of a mark, on the screen. */
function marks(page: Page, where = '[data-testid="image-pager"]') {
  return page.locator(where).evaluate((host) =>
    Array.from(host.querySelectorAll<SVGGElement>("[data-mark]")).map((g) => ({
      key: g.dataset.mark!,
      kind: g.dataset.kind!,
      colour: g.firstElementChild!.getAttribute("fill"),
      pieces: Array.from(g.querySelectorAll("rect, path")).map((el) => {
        const { left, top, right, bottom } = el.getBoundingClientRect();
        return { left, top, right, bottom };
      }),
    })),
  );
}

/** A mark lies on the words: from the first character to the last, over
 *  their whole height, and not on the lines around them. */
function expectOn(
  piece: Rect,
  words: Rect & { scale: number },
  { line = false, down = false } = {},
) {
  const off = 1.5 * words.scale + 1;
  const [a, b] = down
    ? (["top", "bottom"] as const)
    : (["left", "right"] as const);
  expect(Math.abs(piece[a] - words[a])).toBeLessThan(off);
  expect(Math.abs(piece[b] - words[b])).toBeLessThan(off);
  if (line) return;
  const [c, d] = down
    ? (["left", "right"] as const)
    : (["top", "bottom"] as const);
  expect(piece[c]).toBeLessThan(words[c] + off);
  expect(piece[d]).toBeGreaterThan(words[d] - off);
  expect(piece[d] - piece[c]).toBeLessThan(22 * words.scale);
}

/** On a strip, scroll until words are in the middle of the screen. */
async function bring(page: Page, index: number, words: string) {
  await expect(page.locator(`[data-page="${index}"] img`)).toBeVisible();
  const { middle } = await wordsAt(page, index, words);
  await page
    .locator('[data-testid="image-pager"] > div')
    .first()
    .evaluate((el, y) => {
      const box = el.getBoundingClientRect();
      el.scrollTop += y - box.top - box.height / 2;
    }, middle.y);
}

const menuOf = (page: Page) => page.getByTestId("highlight-menu");

/** Draw a selection with the mouse from the first of some words to the
 *  last of others. */
async function drag(page: Page, index: number, from: string, to = from) {
  const a = await wordsAt(page, index, from);
  const b = await wordsAt(page, index, to);
  await page.mouse.move(a.left + 1, a.middle.y);
  await page.mouse.down();
  await page.mouse.move(b.right - 1, b.middle.y, { steps: 6 });
  await page.mouse.up();
}

async function highlight(page: Page) {
  const created = page.waitForResponse(
    (r) => r.request().method() === "POST" && r.url().endsWith("/highlights"),
  );
  await menuOf(page).getByTitle("Highlight", { exact: true }).click();
  return (await (await created).json()) as Row;
}

/** The text of a page has come once the mouse knows it. */
async function textReady(page: Page, index: number, words: string) {
  const { middle } = await wordsAt(page, index, words);
  await expect
    .poll(async () => {
      await page.mouse.move(middle.x - 1, middle.y);
      await page.mouse.move(middle.x, middle.y);
      return page.evaluate(
        ({ x, y }) => getComputedStyle(document.elementFromPoint(x, y)!).cursor,
        middle,
      );
    })
    .toMatch(/text|pointer/);
}

const cursorAt = (page: Page, x: number, y: number) =>
  page.evaluate(
    ([x, y]) => getComputedStyle(document.elementFromPoint(x, y)!).cursor,
    [x, y],
  );

test("a passage selected with the mouse is highlighted, and is there again", async ({
  page,
}) => {
  const bookId = await openRegister(page);
  await textReady(page, 0, "keeper");
  await drag(page, 0, "keeper", "along");
  await expect(menuOf(page)).toBeVisible();
  await expect(menuOf(page).getByTitle(/illustrat/i)).toHaveCount(0);
  // The pages stayed where they were, at the size they were.
  expect(await pagerState(page)).toMatchObject({ page: 0, scale: 1 });

  const words = "keeper counts every lantern along";
  const row = await highlight(page);
  expect(row).toMatchObject({
    text: words,
    cfi_range: await cfiOf(page.request, bookId, 0, words),
    section_index: 0,
    prefix: "The bell ",
    suffix: " the quay, then rests until the tide is in.",
  });
  await expect(menuOf(page)).toBeHidden();

  const look = async () => {
    await expect.poll(async () => (await marks(page)).length).toBe(1);
    const [mark] = await marks(page);
    expect(mark).toMatchObject({ kind: "highlight", colour: "#fef08a" });
    expect(mark.pieces).toHaveLength(2);
    expectOn(mark.pieces[0], await wordsAt(page, 0, "keeper counts every"));
    expectOn(mark.pieces[1], await wordsAt(page, 0, "lantern along"));
  };
  await look();
  await openComic(page, bookId);
  await look();
});

test("the mouse says what is under it, and two clicks take a word", async ({
  page,
}) => {
  await openRegister(page, [{ page: 0, words: "Nobody else" }]);
  await textReady(page, 0, "keeper");
  const { middle } = await wordsAt(page, 0, "keeper");
  expect(await cursorAt(page, middle.x, middle.y)).toBe("text");
  const saved = (await wordsAt(page, 0, "Nobody")).middle;
  await page.mouse.move(saved.x, saved.y);
  await expect.poll(() => cursorAt(page, saved.x, saved.y)).toBe("pointer");
  const blank = { x: middle.x, y: middle.y + 260 };
  await page.mouse.move(blank.x, blank.y);
  await expect.poll(() => cursorAt(page, blank.x, blank.y)).toBe("default");

  await page.mouse.dblclick(middle.x, middle.y);
  await expect(menuOf(page)).toBeVisible();
  expect((await pagerState(page)).scale).toBe(1);
  const selection = (await marks(page)).find((m) => m.kind === "selection")!;
  expect(selection.pieces).toHaveLength(1);
  expectOn(selection.pieces[0], await wordsAt(page, 0, "keeper"));

  // A click beside it closes the menu and does nothing else.
  await page.mouse.click(blank.x, blank.y);
  await expect(menuOf(page)).toBeHidden();
  expect((await marks(page)).map((m) => m.kind)).toEqual(["highlight"]);

  await page.waitForTimeout(400);
  await page.mouse.dblclick(blank.x, blank.y);
  await expect.poll(async () => (await pagerState(page)).scale).toBe(2.5);
});

test("what is selected can be copied from the keyboard", async ({ page }) => {
  await openRegister(page);
  await textReady(page, 0, "keeper");
  await drag(page, 0, "bell keeper");
  await expect(menuOf(page)).toBeVisible();
  await page.evaluate(() => {
    window.addEventListener("copy", (e) => {
      const data = e.clipboardData?.getData("text/plain");
      (window as unknown as { __copied?: string }).__copied = data;
    });
  });
  await page.keyboard.press("Control+c");
  await expect
    .poll(() =>
      page.evaluate(
        () => (window as unknown as { __copied?: string }).__copied,
      ),
    )
    .toBe("bell keeper");
  await expect(menuOf(page)).toBeHidden();
});

test("enlarged, text is selected and marked where it is", async ({ page }) => {
  await openRegister(page, [{ page: 0, words: "lantern along" }]);
  await textReady(page, 0, "keeper");
  const { middle } = await wordsAt(page, 0, "counts");
  await page.mouse.move(middle.x, middle.y);
  await page.keyboard.down("Control");
  for (let i = 0; i < 12; i++) await page.mouse.wheel(0, -100);
  await page.keyboard.up("Control");
  expect((await pagerState(page)).scale).toBeGreaterThan(3);
  await expect(page.locator('[data-testid="pager-detail"] canvas')).toHaveCount(
    1,
  );
  const [saved] = await marks(page);
  expectOn(saved.pieces[0], await wordsAt(page, 0, "lantern along"));

  await drag(page, 0, "counts");
  await expect(menuOf(page)).toBeVisible();
  const row = await highlight(page);
  expect(row.text).toBe("counts");
  await expect.poll(async () => (await marks(page)).length).toBe(2);
  expectOn(
    (await marks(page)).find((m) => m.key === row.id)!.pieces[0],
    await wordsAt(page, 0, "counts"),
  );
  // Nothing was moved by it, and the sharp layer still lies beneath.
  await expect(page.locator('[data-testid="pager-detail"] canvas')).toHaveCount(
    1,
  );
  // On blank paper a drag moves the page, and the marks with it.
  const before = (await marks(page))[0].pieces[0];
  const blank = await wordsAt(page, 0, "rests");
  await page.mouse.move(blank.left, blank.bottom + 80);
  await page.mouse.down();
  await page.mouse.move(blank.left, blank.bottom + 20, { steps: 4 });
  await page.mouse.up();
  await expect(menuOf(page)).toBeHidden();
  const moved = async () => (await marks(page))[0].pieces[0];
  await expect
    .poll(async () => Math.round(before.top - (await moved()).top))
    .toBe(60);
  expectOn(await moved(), await wordsAt(page, 0, "lantern along"));
});

const MODES = [
  "Double page",
  "Continuous vertical",
  "Continuous horizontal",
  "Webtoon",
];
for (const mode of MODES)
  test(`marks lie on the words: ${mode}`, async ({ page }) => {
    await openRegister(page, [
      { page: 1, words: "leave the reader", color: "blue:underline" },
      { page: 2, words: "columns", color: "green" },
    ]);
    await setPagerSetting(page, "setting-pager-mode", mode);
    try {
      await page.evaluate(() => window.__beepubReaderNG.pager.goTo(1));
      const underline = async () =>
        (await marks(page)).find((m) => m.kind === "underline");
      await expect.poll(underline).toBeTruthy();
      if (mode !== "Double page") await bring(page, 1, "nowhere");
      const line = (await underline())!;
      expect(line.colour).toBe("#3b82f6");
      const words = await wordsAt(page, 1, "leave the reader");
      expectOn(line.pieces[0], words, { line: true });
      expect(line.pieces[0].top).toBeGreaterThan(words.bottom - 2);

      // Selecting works there too, on the page it is on.
      await textReady(page, 1, "nowhere");
      const scroller = page
        .locator('[data-testid="image-pager"] > div')
        .first();
      const offset = () =>
        scroller.evaluate((el) => [el.scrollLeft, el.scrollTop]);
      const at = await offset();
      await drag(page, 1, "nowhere blank");
      await expect(menuOf(page)).toBeVisible();
      expect(await offset()).toEqual(at);
      const selection = (await marks(page)).find(
        (m) => m.kind === "selection",
      )!;
      expectOn(selection.pieces[0], await wordsAt(page, 1, "nowhere blank"));
      await page.keyboard.press("Escape");
      await expect(menuOf(page)).toBeHidden();

      if (mode !== "Double page")
        await page.evaluate(() => window.__beepubReaderNG.pager.goTo(2));
      const down = async () =>
        (await marks(page)).find((m) => m.colour === "#bbf7d0");
      await expect.poll(down).toBeTruthy();
      expectOn((await down())!.pieces[0], await wordsAt(page, 2, "columns"), {
        down: true,
      });
    } finally {
      await setPagerSetting(page, "setting-pager-mode", "Single page");
    }
  });

test.describe("curled", () => {
  // (Offered where there is a finger to curl with.)
  test.use({ hasTouch: true });
  test("a mark turns with its page", async ({ page }) => {
    await openRegister(page, [
      { page: 0, words: "keeper counts" },
      { page: 1, words: "leave the reader" },
    ]);
    await setPagerSetting(page, "setting-pager-turn", "Curl");
    try {
      await expect.poll(async () => (await marks(page)).length).toBe(1);
      const { y } = (await wordsAt(page, 0, "rests")).middle;
      const box = (await page.getByTestId("image-pager").boundingBox())!;
      await page.mouse.move(box.x + box.width - 40, y + 250);
      await page.mouse.down();
      await page.mouse.move(box.x + box.width - 160, y + 240, { steps: 8 });
      const curl = '[data-testid="pager-curl"]';
      await expect
        .poll(async () => (await marks(page, curl)).length)
        .toBeGreaterThanOrEqual(3);
      // The next page lies flat beneath the sheet: its mark on its words.
      const words = await wordsAt(page, 0, "keeper");
      const under = (await marks(page, curl)).find(
        (m) =>
          Math.abs(
            m.pieces[0].right - m.pieces[0].left - 16 * EM * words.scale,
          ) < 3,
      )!;
      const picture0 = await picture(page, 0);
      const left = picture0.x + (16 + 4 * EM) * words.scale;
      expect(Math.abs(under.pieces[0].left - left)).toBeLessThan(3);
      await page.mouse.move(box.x + 100, y + 200, { steps: 8 });
      await page.mouse.up();
      await expect.poll(async () => (await pagerState(page)).page).toBe(1);
      await expect.poll(async () => (await marks(page)).length).toBe(1);
      expectOn(
        (await marks(page))[0].pieces[0],
        await wordsAt(page, 1, "leave the reader"),
      );
    } finally {
      await setPagerSetting(page, "setting-pager-turn", "None");
    }
  });
});

test("a highlight is restyled, given a note and removed", async ({ page }) => {
  const bookId = await openRegister(page, [
    { page: 0, words: "keeper counts" },
  ]);
  await expect.poll(async () => (await marks(page)).length).toBe(1);
  const open = async () => {
    const { middle } = await wordsAt(page, 0, "keeper");
    await page.mouse.click(middle.x, middle.y);
    await expect(menuOf(page)).toBeVisible();
  };
  const saved = async () => (await rows(page.request, bookId))[0];

  await open();
  await menuOf(page).getByRole("button", { name: "pink" }).click();
  await expect.poll(async () => (await saved()).color).toBe("pink");
  await open();
  await menuOf(page).getByTitle("Squiggly").click();
  await expect.poll(async () => (await saved()).color).toBe("pink:squiggly");
  await expect.poll(async () => (await marks(page))[0].kind).toBe("squiggly");

  await open();
  await menuOf(page).getByTitle("Note").click();
  await page.getByRole("dialog").getByRole("textbox").fill("Ask the pilot.");
  await page.getByRole("dialog").getByRole("button", { name: "Save" }).click();
  await expect.poll(async () => (await saved()).note).toBe("Ask the pilot.");

  await open();
  await menuOf(page).getByTitle("Remove highlight").click();
  await expect.poll(async () => (await marks(page)).length).toBe(0);
  await expect
    .poll(async () => (await rows(page.request, bookId)).length)
    .toBe(0);
});

test("a jump from the list is a visit, with a way back", async ({ page }) => {
  const bookId = await openRegister(
    page,
    [{ page: 3, words: "A cormorant closes" }],
    1,
  );
  const progress = async () =>
    (await (await page.request.get(`/api/books/${bookId}/progress`)).json())
      .section_index as number;
  await page
    .getByTestId("ng-chrome")
    .getByRole("button", { name: "Highlights" })
    .click();
  await expect(page.getByText("Illustrations")).toHaveCount(0);
  await page.getByText("A cormorant closes").click();
  await expect.poll(async () => (await pagerState(page)).page).toBe(3);
  await expect(page.getByTestId("ng-peek-return")).toBeVisible();
  await page.waitForTimeout(2500);
  expect(await progress()).toBe(0);
  await page.getByTestId("ng-peek-return").click();
  await expect.poll(async () => (await pagerState(page)).page).toBe(1);
  await expect(page.getByTestId("ng-peek-return")).toHaveCount(0);

  // Visited again, and read on from there.
  await page
    .getByTestId("ng-chrome")
    .getByRole("button", { name: "Highlights" })
    .click();
  await page.getByText("A cormorant closes").click();
  await expect.poll(async () => (await pagerState(page)).page).toBe(3);
  await page.keyboard.press("ArrowRight");
  await expect.poll(progress).toBe(4);
});

test("a highlight whose text has moved is found again", async ({ page }) => {
  const bookId = await openRegister(page);
  // Saved when the page was read another way, and on another page.
  const words = ["else hears the", "cormorant closes"];
  for (const text of words)
    await page.request.post(`/api/books/${bookId}/highlights`, {
      data: {
        cfi_range: "epubcfi(/6/2!/4/2,/1:0,/1:3)",
        text,
        color: "yellow",
        section_index: 0,
      },
    });
  await openComic(page, bookId);
  const places = async () =>
    (await rows(page.request, bookId)).map((h) => h.cfi_range).sort();
  await expect
    .poll(places)
    .toEqual(
      [
        await cfiOf(page.request, bookId, 0, words[0]),
        await cfiOf(page.request, bookId, 3, words[1]),
      ].sort(),
    );
  await expect.poll(async () => (await marks(page)).length).toBe(1);
  expectOn((await marks(page))[0].pieces[0], await wordsAt(page, 0, words[0]));
});

test("a link to a passage brings it on screen on a strip", async ({ page }) => {
  const bookId = await openRegister(page, [
    { page: 3, words: "cormorant closes" },
  ]);
  await setPagerSetting(page, "setting-pager-mode", "Webtoon");
  try {
    const cfi = encodeURIComponent(
      await cfiOf(page.request, bookId, 3, "cormorant closes"),
    );
    await page.goto(`/books/${bookId}/read?cfi=${cfi}`);
    await expect.poll(async () => (await marks(page)).length).toBe(1);
    const words = await wordsAt(page, 3, "cormorant closes");
    const box = (await page.getByTestId("image-pager").boundingBox())!;
    expect(words.top).toBeGreaterThan(box.y);
    expect(words.bottom).toBeLessThan(box.y + box.height);
    expectOn((await marks(page))[0].pieces[0], words);
    // It rests there, and is no place the reader has read to.
    await page.waitForTimeout(3000);
    expect((await pagerState(page)).page).toBe(3);
    const saved = await page.request.get(`/api/books/${bookId}/progress`);
    expect((await saved.json()).section_index).toBe(0);
  } finally {
    await setPagerSetting(page, "setting-pager-mode", "Single page");
  }
});

test("links lead to their line, with a way back, or out of the book", async ({
  page,
  context,
}) => {
  const title = "Harbour Pilot Notes";
  const bookId = await seedPdf(page.request, title, () =>
    buildPdf(title, [
      {
        text: [
          { text: "The channel is narrow [7] here.", x: 60, y: 120 },
          { text: "See https://harbour.example/tides", x: 60, y: 200 },
        ],
        links: [
          { at: [258, 108, 27, 16], to: { page: 2, y: 290 } },
          { at: [96, 188, 261, 16], to: "https://harbour.example/tides" },
        ],
      },
      { text: [{ text: "Nothing to see.", x: 60, y: 120 }] },
      {
        text: [
          { text: "6. The sixth note.", x: 60, y: 280 },
          { text: "7. The seventh note.", x: 60, y: 304 },
        ],
      },
    ]),
  );
  await resetProgress(page.request, bookId, "epubcfi(/6/2!/4)");
  await openComic(page, bookId);
  const { x, y, width } = await picture(page, 0);
  const scale = width / SIZE[0];
  const on = (px: number, py: number) =>
    [x + px * scale, y + py * scale] as const;
  const pager = page.getByTestId("image-pager");
  await expect(async () => {
    await page.mouse.move(...on(30, 300));
    await page.mouse.move(...on(270, 116));
    await expect(pager.locator("> div").first()).toHaveCSS("cursor", "pointer");
  }).toPass();

  await page.mouse.click(...on(270, 116));
  await expect.poll(async () => (await pagerState(page)).page).toBe(2);
  // The seventh note is pointed out, and only that.
  await expect.poll(async () => (await marks(page)).length).toBe(1);
  const [{ pieces }] = await marks(page);
  const there = await picture(page, 2);
  expect(pieces).toHaveLength(1);
  const middle = (pieces[0].top + pieces[0].bottom) / 2;
  expect(Math.abs((middle - there.y) / scale - 300)).toBeLessThan(5);
  await page.getByTestId("ng-peek-return").click();
  await expect.poll(async () => (await pagerState(page)).page).toBe(0);

  await context.route("https://harbour.example/**", (route) =>
    route.fulfill({ body: "Tides" }),
  );
  const opened = context.waitForEvent("page");
  await page.mouse.click(...on(200, 196));
  await expect(await opened).toHaveURL("https://harbour.example/tides");
  expect((await pagerState(page)).page).toBe(0);
});

test("the browser does not go by a package it kept", async ({ page }) => {
  const bookId = await seedPdf(page.request, REGISTER, register);
  await page.addInitScript(() => {
    const ask = window.fetch;
    const asked: unknown[] = ((window as any).packagesAsked = []);
    window.fetch = (input, init) => {
      if (String(input).endsWith(".opf")) asked.push(init?.cache);
      return ask(input, init);
    };
  });
  await openComic(page, bookId);
  expect(await page.evaluate(() => (window as any).packagesAsked)).toEqual([
    "no-cache",
  ]);
});

test("a search finds words by page, and points them out", async ({ page }) => {
  await openRegister(page);
  await page.getByRole("button", { name: "Search in Book" }).click();
  await page.getByPlaceholder("Search...").fill("LANTERN");
  await expect(page.getByText("2 results")).toBeVisible();
  await expect(page.getByText("Evening · Page 1")).toBeVisible();
  await page.getByText("Morning · Page 5").click();
  await expect.poll(async () => (await pagerState(page)).page).toBe(4);
  await expect.poll(async () => (await marks(page)).length).toBe(1);
  const [flash] = await marks(page);
  expect(flash.colour).toBe("#fed7aa");
  expectOn(flash.pieces[0], await wordsAt(page, 4, "lantern"));
  await expect
    .poll(async () => (await marks(page)).length, { timeout: 6000 })
    .toBe(0);
});

test("the companion is asked about the passage", async ({ page }) => {
  await page.route("**/api/ai/status", (route) =>
    route.fulfill({
      json: { companion: true, tag: true, image: true, embedding: true },
    }),
  );
  await openRegister(page);
  await textReady(page, 0, "keeper");
  await drag(page, 0, "bell keeper");
  await expect(menuOf(page).getByTitle(/illustrat/i)).toHaveCount(0);
  await menuOf(page)
    .getByTitle(/companion/i)
    .click();
  await expect(menuOf(page)).toBeHidden();
  await expect(page.getByText("bell keeper", { exact: false })).toBeVisible();
});

test("a PDF of pictures offers none of it", async ({ page }) => {
  const title = "Harbour Chart Scans";
  const bookId = await seedPdf(page.request, title, () =>
    buildPdf(title, [{ draw: fill([90, 120, 230], 40, 40, 340, 500) }]),
  );
  await openComic(page, bookId);
  const chrome = page.getByTestId("ng-chrome");
  await expect(
    chrome.getByRole("button", { name: "Table of contents" }),
  ).toBeVisible();
  for (const name of [/search/i, /highlight/i, /companion/i])
    await expect(chrome.getByRole("button", { name })).toHaveCount(0);
});

test.describe("by finger", () => {
  test.use(iphone);

  test("a long press takes a word, and drawn on takes more", async ({
    page,
    context,
  }) => {
    await openRegister(page);
    const cdp = await context.newCDPSession(page);
    const from = await wordsAt(page, 0, "keeper");
    const to = await wordsAt(page, 0, "lantern");
    const touch = (
      type: "touchStart" | "touchMove" | "touchEnd",
      at?: object,
    ) =>
      cdp.send("Input.dispatchTouchEvent", {
        type,
        touchPoints: at ? [at as { x: number; y: number }] : [],
      });
    await touch("touchStart", from.middle);
    await expect
      .poll(async () => (await marks(page))[0]?.kind)
      .toBe("selection");
    expectOn((await marks(page))[0].pieces[0], from);
    await expect(menuOf(page)).toBeHidden();
    for (const f of [0.3, 0.6, 1])
      await touch("touchMove", {
        x: from.middle.x + (to.middle.x - from.middle.x) * f,
        y: from.middle.y + (to.middle.y - from.middle.y) * f,
      });
    await touch("touchEnd");
    await expect(menuOf(page)).toBeVisible();
    await page.waitForTimeout(500);
    await expect(menuOf(page)).toBeVisible();
    const [selection] = await marks(page);
    expect(selection.pieces).toHaveLength(2);
    expectOn(selection.pieces[1], to);

    // A tap where a page would turn only closes the menu.
    await touchTap(cdp, { x: 20, y: 500 }, 60);
    await expect(menuOf(page)).toBeHidden();
    expect((await pagerState(page)).page).toBe(0);

    await touchTap(cdp, from.middle, 700);
    const row = await highlight(page);
    expect(row.text).toBe("keeper");
    await page.waitForTimeout(400);
    await touchTap(cdp, from.middle, 60);
    await expect(
      menuOf(page).getByRole("button", { name: "pink" }),
    ).toBeVisible();
  });

  test("taps at the edges and swipes turn pages, on text as well", async ({
    page,
    context,
  }) => {
    await openRegister(page, [], 1);
    const cdp = await context.newCDPSession(page);
    const at = async () => (await pagerState(page)).page;
    const words = await wordsAt(page, 1, "leave the reader");
    const right = await wordsAt(page, 1, "touch");
    const left = await wordsAt(page, 1, "and");
    await touchTap(cdp, right.middle, 60);
    await expect.poll(at).toBe(2);
    await page.evaluate(() => window.__beepubReaderNG.pager.goTo(1));
    await page.waitForTimeout(400);
    await touchTap(cdp, left.middle, 60);
    await expect.poll(at).toBe(0);
    await page.evaluate(() => window.__beepubReaderNG.pager.goTo(1));
    await swipe(cdp, words.middle, {
      x: words.middle.x - 120,
      y: words.middle.y + 5,
    });
    await expect.poll(at).toBe(2);
    await expect(menuOf(page)).toBeHidden();
    // Two taps on text enlarge, as ever.
    await page.evaluate(() => window.__beepubReaderNG.pager.goTo(1));
    await page.waitForTimeout(400);
    await touchTap(cdp, words.middle, 30);
    await touchTap(cdp, words.middle, 30);
    await expect.poll(async () => (await pagerState(page)).scale).toBe(2.5);
  });

  test("a strip holds still under a selection, and scrolls otherwise", async ({
    page,
    context,
  }) => {
    await page.addInitScript(() =>
      localStorage.setItem("reader-pager-mode", "webtoon"),
    );
    await openRegister(page);
    expect((await pagerState(page)).flow).toBe("webtoon");
    const cdp = await context.newCDPSession(page);
    const scrolled = () =>
      page
        .locator('[data-testid="image-pager"] > div')
        .first()
        .evaluate((el) => el.scrollTop);
    await page.waitForTimeout(500);
    const top = await scrolled();
    const from = await wordsAt(page, 0, "Nobody");
    const touch = (
      type: "touchStart" | "touchMove" | "touchEnd",
      at?: object,
    ) =>
      cdp.send("Input.dispatchTouchEvent", {
        type,
        touchPoints: at ? [at as { x: number; y: number }] : [],
      });
    await touch("touchStart", from.middle);
    await page.waitForTimeout(450);
    for (const dy of [20, 50, 90, 120]) {
      await touch("touchMove", { x: from.middle.x, y: from.middle.y - dy });
      await page.waitForTimeout(30);
    }
    await touch("touchEnd");
    await expect(menuOf(page)).toBeVisible();
    expect(await scrolled()).toBe(top);
    expect((await marks(page))[0].pieces.length).toBeGreaterThan(2);

    await touchTap(cdp, { x: 200, y: 600 }, 60);
    await expect(menuOf(page)).toBeHidden();
    await swipe(cdp, from.middle, {
      x: from.middle.x,
      y: from.middle.y - 150,
    });
    await expect.poll(scrolled).toBeGreaterThan(top + 50);
    await expect(menuOf(page)).toBeHidden();
  });
});

test.describe("in the app", () => {
  test.beforeEach(({ page, baseURL }) =>
    simulateApp(page, { serverUrl: baseURL!.replace(/\/$/, "") }),
  );

  test("without a connection a copy is highlighted and searched", async ({
    page,
  }) => {
    const bookId = await openRegister(page);
    await page.goto(`/books/${bookId}`);
    await page
      .getByRole("button", { name: "Download to this device" })
      .first()
      .click();
    await expect(
      page.getByRole("button", { name: /Downloaded to this device/ }).first(),
    ).toBeVisible({ timeout: 30_000 });
    await page.route("**/api/**", (route) => route.abort());
    await openComic(page, bookId);
    await textReady(page, 0, "keeper");
    await drag(page, 0, "keeper");
    await menuOf(page).getByTitle("Highlight", { exact: true }).click();
    await expect.poll(async () => (await marks(page)).length).toBe(1);
    await openComic(page, bookId);
    await expect.poll(async () => (await marks(page)).length).toBe(1);
    expectOn(
      (await marks(page))[0].pieces[0],
      await wordsAt(page, 0, "keeper"),
    );
    await page.getByRole("button", { name: "Search in Book" }).click();
    await page.getByPlaceholder("Search...").fill("cormorant");
    await expect(page.getByText("Morning · Page 4")).toBeVisible();
  });
});
