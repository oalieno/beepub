import { test, expect, type Page } from "@playwright/test";
import { ADMIN_STATE } from "./helpers";
import {
  location,
  openBook,
  resetProgress,
  seedFixture,
  type Fixture,
} from "./ng-helpers";

/**
 * What a page holds, at its edges: a first line set out to the left has
 * the room it needs, a picture as large as the page shares it with the
 * blank frame round it instead of leaving that frame a page of its own,
 * and a chapter ends where there is nothing more to see.
 */

test.use({ storageState: ADMIN_STATE });
test.setTimeout(120_000);

/** Sections: a tall cover; a full-page svg after an empty heading and an
 *  empty paragraph; a wide picture in a padded box amid text; paragraphs
 *  with a negative text-indent and no margin; a chapter that ends in
 *  forty blank lines and a hidden one. */
const EDGES_BOOK: Fixture = {
  file: "e2e-page-edges-book.epub",
  title: "紙傘巷雨季札記",
  readyText: "",
};
const [COVER, PLATE, FRAMED, HANGING, TRAILING] = [0, 1, 2, 3, 4];
/** The cover, by its body: there is no text in it to name. (A place that
 *  is not found is looked for again by its percentage, and the reader is
 *  still on the way there when `openBook` goes to the first page.) */
const START = "epubcfi(/6/2!/4)";

/** As web-reader exports are made: a cover whose body is set out of the
 *  flow, `width: 100%`, the picture in a table cell; and code the book
 *  keeps on lines wider than a phone. */
const EXPORTED_BOOK: Fixture = {
  file: "e2e-web-export-book.epub",
  title: "The Paper Lighthouse Logbook",
  readyText: "",
};

async function goTo(page: Page, index: number) {
  await page.evaluate(
    (i) => window.__beepubReaderNG.core.goTo(i) as Promise<unknown>,
    index,
  );
  await expect.poll(async () => (await location(page)).index).toBe(index);
  await page.waitForTimeout(200);
}

/** The section's pages: how many, which have nothing on them, and how
 *  far anything on them reaches past an edge (px). */
const pages = (page: Page) =>
  page.evaluate(() => {
    const { core, paginator } = window.__beepubReaderNG;
    const doc: Document = core.getContents()[0].doc;
    const win = doc.defaultView!;
    const vertical = win
      .getComputedStyle(doc.body)
      .writingMode.startsWith("vertical");
    const root = doc.documentElement.getBoundingClientRect();
    const size = vertical ? root.height : root.width;
    const count = paginator.pages - 2;
    const used = new Set<number>();
    let past = 0;
    const see = (r: DOMRect) => {
      if (r.width < 1 || r.height < 1) return;
      const from = vertical ? r.top - root.top : r.left - root.left;
      const to = vertical ? r.bottom - root.top : r.right - root.left;
      const at = Math.floor((from + to) / 2 / size);
      used.add(at);
      past = Math.max(past, at * size - from, to - (at + 1) * size);
      past = Math.max(
        past,
        vertical ? root.left - r.left : root.top - r.top,
        vertical ? r.right - root.right : r.bottom - root.bottom,
      );
    };
    const walker = doc.createTreeWalker(doc.body, NodeFilter.SHOW_TEXT);
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      if (!/\S/.test((n as Text).data)) continue;
      const range = doc.createRange();
      range.selectNodeContents(n);
      for (const r of Array.from(range.getClientRects())) see(r);
    }
    for (const el of Array.from(doc.querySelectorAll("img, svg")))
      see(el.getBoundingClientRect());
    return {
      vertical,
      count,
      past: Math.round(past),
      blank: Array.from({ length: count }, (_, i) => i).filter(
        (i) => !used.has(i),
      ),
      beyond: Array.from(used).filter((i) => i < 0 || i >= count),
    };
  });

for (const mode of ["horizontal", "vertical"] as const)
  for (const [name, viewport] of Object.entries({
    "a wide window": { width: 1600, height: 1000 },
    "a phone": { width: 390, height: 780 },
  }))
    test(`no empty page and nothing past an edge (${mode}, ${name})`, async ({
      page,
    }) => {
      await page.setViewportSize(viewport);
      const id = await seedFixture(page.request, EDGES_BOOK);
      await resetProgress(page.request, id, START);
      await page.addInitScript(
        ([key, value]) => localStorage.setItem(key, value),
        [`reader-writing-mode:${id}`, mode],
      );
      await openBook(page, id, {}, EDGES_BOOK);
      for (const index of [COVER, PLATE, FRAMED, HANGING, TRAILING]) {
        await goTo(page, index);
        const found = await pages(page);
        expect({ index, ...found }).toMatchObject({
          index,
          vertical: mode === "vertical",
          blank: [],
          beyond: [],
        });
        expect(found.past).toBeLessThanOrEqual(1);
        if (index === COVER || index === PLATE) expect(found.count).toBe(1);
      }
      // A margin the book did leave counts (`2em` on the left is one for
      // horizontal text; for vertical, the paragraph's `1em` at the top).
      await goTo(page, HANGING);
      const padding = await page.evaluate(() => {
        const { doc } = window.__beepubReaderNG.core.getContents()[0];
        return doc.defaultView.getComputedStyle(doc.querySelector(".kept"))
          .paddingInlineStart;
      });
      expect(padding).toBe(mode === "vertical" ? "18px" : "0px");
    });

test("a picture follows the page it is on, whatever page came before", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1600, height: 1000 });
  const id = await seedFixture(page.request, EDGES_BOOK);
  await resetProgress(page.request, id, START);
  await openBook(page, id, {}, EDGES_BOOK);
  await goTo(page, COVER);
  for (const viewport of [
    { width: 1600, height: 600 },
    { width: 500, height: 900 },
    { width: 1600, height: 1000 },
  ]) {
    await page.setViewportSize(viewport);
    await expect
      .poll(async () => {
        const { count, past } = await pages(page);
        return { count, past: past <= 1 };
      })
      .toEqual({ count: 1, past: true });
  }
});

for (const [name, viewport] of Object.entries({
  "a wide window": { width: 1600, height: 1000 },
  "a phone": { width: 390, height: 780 },
}))
  test(`a web export's cover is on one page and its code within the pages (${name})`, async ({
    page,
  }) => {
    await page.setViewportSize(viewport);
    const id = await seedFixture(page.request, EXPORTED_BOOK);
    await resetProgress(page.request, id);
    await openBook(page, id, { turn: "fade" }, EXPORTED_BOOK);
    await goTo(page, 0);
    expect(await pages(page)).toMatchObject({ count: 1, blank: [] });
    expect((await pages(page)).past).toBeLessThanOrEqual(1);
    await goTo(page, 1);
    expect((await pages(page)).past).toBeLessThanOrEqual(1);
  });

test("a web export's cover and code are within the strip on a phone", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 780 });
  const id = await seedFixture(page.request, EXPORTED_BOOK);
  await resetProgress(page.request, id);
  await openBook(page, id, { turn: "scroll" }, EXPORTED_BOOK);
  const widest = (index: number) =>
    page.evaluate((index) => {
      const at = window.__beepubReaderNG.core
        .getContents()
        .find((c: { index: number }) => c.index === index);
      if (!at) return null;
      const doc: Document = at.doc;
      const range = doc.createRange();
      const rects = Array.from(doc.querySelectorAll("img, pre, p")).flatMap(
        (el) => {
          if (el.localName === "img") return [el.getBoundingClientRect()];
          range.selectNodeContents(el);
          return Array.from(range.getClientRects());
        },
      );
      return Math.round(Math.max(...rects.map((r) => r.right)));
    }, index);
  for (const index of [0, 1])
    await expect.poll(() => widest(index)).toBeLessThanOrEqual(390);
});
