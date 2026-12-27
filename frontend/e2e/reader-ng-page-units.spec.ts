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
 * A book's vw and vh mean the page it is read on, not the window: in a
 * wide window a box of `min-width: 90vw` was wider than the page, and
 * the lines centred in it were cut in two by the page's edge.
 */

test.use({ storageState: ADMIN_STATE });
test.setTimeout(120_000);

/** Three dedications of three lines, each in a box set in vw (by the
 *  stylesheet, by the chapter's own <style>, by a style attribute), then
 *  a chapter of text headed by a class named `mt-5vh`. */
const UNITS_BOOK: Fixture = {
  file: "e2e-page-units-book.epub",
  title: "鹽亭量尺小冊",
  readyText: "獻給在鹽亭量過潮水的每一個人",
};

async function goTo(page: Page, index: number) {
  await page.evaluate(
    (i) => window.__beepubReaderNG.core.goTo(i) as Promise<unknown>,
    index,
  );
  await expect.poll(async () => (await location(page)).index).toBe(index);
}

/** How far the section's text reaches past its first page, px. */
const past = (page: Page) =>
  page.evaluate(() => {
    const doc: Document = window.__beepubReaderNG.core.getContents()[0].doc;
    const box = doc.documentElement.getBoundingClientRect();
    const rects = Array.from(doc.querySelectorAll("p")).flatMap((p) => {
      const range = doc.createRange();
      range.selectNodeContents(p);
      return Array.from(range.getClientRects());
    });
    return {
      lines: rects.length,
      past: Math.max(
        0,
        ...rects.flatMap((r) => [
          box.left - r.left,
          r.right - box.right,
          box.top - r.top,
          r.bottom - box.bottom,
        ]),
      ),
    };
  });

for (const mode of ["horizontal", "vertical"] as const)
  for (const [name, viewport] of Object.entries({
    "a wide window": { width: 1700, height: 900 },
    "a phone": { width: 390, height: 780 },
  }))
    test(`boxes set in vw and vh fit the page (${mode}, ${name})`, async ({
      page,
    }) => {
      await page.setViewportSize(viewport);
      const id = await seedFixture(page.request, UNITS_BOOK);
      await resetProgress(page.request, id);
      await page.addInitScript(
        ([key, value]) => localStorage.setItem(key, value),
        [`reader-writing-mode:${id}`, mode],
      );
      await openBook(page, id, {}, UNITS_BOOK);
      for (const index of [0, 1, 2]) {
        await goTo(page, index);
        const found = await past(page);
        expect(found.lines).toBeGreaterThan(2);
        expect(found.past).toBeLessThan(1);
      }
      // The window made another size: the boxes follow.
      await goTo(page, 0);
      await page.setViewportSize({ width: 700, height: 700 });
      const box = () =>
        page.evaluate(() => {
          const { doc } = window.__beepubReaderNG.core.getContents()[0];
          return doc.querySelector(".dedication").getBoundingClientRect().width;
        });
      await expect.poll(box).toBeLessThan(700);
      await expect.poll(async () => (await past(page)).past).toBeLessThan(1);
    });

test("a class named after a unit keeps its name", async ({ page }) => {
  const id = await seedFixture(page.request, UNITS_BOOK);
  await resetProgress(page.request, id);
  await openBook(page, id, {}, UNITS_BOOK);
  await goTo(page, 3);
  const color = await page.evaluate(() => {
    const { doc } = window.__beepubReaderNG.core.getContents()[0];
    return doc.defaultView.getComputedStyle(doc.querySelector("h1")).color;
  });
  expect(color).toBe("rgb(1, 2, 3)");
});

test("in the scroll mode too", async ({ page }) => {
  await page.setViewportSize({ width: 1700, height: 900 });
  const id = await seedFixture(page.request, UNITS_BOOK);
  await resetProgress(page.request, id);
  await openBook(page, id, { turn: "scroll" }, UNITS_BOOK);
  const boxes = await page.evaluate(() => {
    const contents = window.__beepubReaderNG.core.getContents();
    const { doc } = contents[0];
    const box = doc.querySelector(".dedication").getBoundingClientRect();
    return { width: box.width, body: doc.body.getBoundingClientRect().width };
  });
  expect(boxes.width).toBeLessThanOrEqual(boxes.body);
});
