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
 * Chapters wrapped in a box that does not break across pages (overflow
 * hidden or scrolling, inline-block): all of the text is on some page,
 * and a page turn goes to the next page rather than the next chapter.
 */

test.use({ storageState: ADMIN_STATE, viewport: { width: 420, height: 760 } });
test.setTimeout(120_000);

/** Chapter 1 in `overflow: hidden`, 2 in the same with `height: 100%`, 3
 *  mostly in a bordered inline-block, 4 a 300px scrolling box and code. */
const BOXED_BOOK: Fixture = {
  file: "e2e-boxed-chapters-book.epub",
  title: "堤岸木箱札記",
  readyText: "箱冊甲章第001段",
};

/** Where each paragraph of the chapter on screen is: the page it begins
 *  on, and whether any of it lies outside the pages' height or width. */
const paragraphs = (page: Page, leftward = false) =>
  page.evaluate((leftward) => {
    const { core, paginator } = window.__beepubReaderNG;
    const doc: Document = core.getContents()[0].doc;
    const root = doc.documentElement.getBoundingClientRect();
    const size = leftward ? root.height : root.width;
    return Array.from(doc.querySelectorAll("p, pre")).map((p) => {
      const rects = Array.from(p.getClientRects());
      const first = rects[0];
      return {
        text: (p.textContent ?? "").slice(0, 9),
        page: Math.floor(
          leftward
            ? (first.top - root.top) / size
            : (first.left - root.left) / size,
        ),
        pages: paginator.pages as number,
        cut: rects.some((r) =>
          leftward
            ? r.left < root.left - 1 || r.right > root.right + 1
            : r.top < root.top - 1 || r.bottom > root.bottom + 1,
        ),
      };
    });
  }, leftward);

async function goTo(page: Page, index: number) {
  await page.evaluate(
    (i) => window.__beepubReaderNG.core.goTo(i) as Promise<unknown>,
    index,
  );
  await expect.poll(async () => (await location(page)).index).toBe(index);
}

for (const mode of ["horizontal", "vertical"] as const) {
  test(`every paragraph of a boxed chapter is on a page (${mode})`, async ({
    page,
  }) => {
    const id = await seedFixture(page.request, BOXED_BOOK);
    await resetProgress(page.request, id);
    await page.addInitScript(
      ([key, value]) => localStorage.setItem(key, value),
      [`reader-writing-mode:${id}`, mode],
    );
    await openBook(page, id, {}, BOXED_BOOK);
    for (const index of [0, 1, 2, 3]) {
      await goTo(page, index);
      const found = await paragraphs(page, mode === "vertical");
      expect(found.length).toBeGreaterThan(30);
      expect(found.filter((p) => p.cut)).toEqual([]);
      const last = found.at(-1)!;
      expect(last.page).toBeGreaterThan(3);
      // In order, each on the page of the one before or a later one.
      const order = found.map((p) => p.page);
      expect(order).toEqual([...order].sort((a, b) => a - b));
    }
  });
}

test("a page turn in a boxed chapter goes to its next page", async ({
  page,
}) => {
  const id = await seedFixture(page.request, BOXED_BOOK);
  await resetProgress(page.request, id);
  await openBook(page, id, {}, BOXED_BOOK);
  let turns = 0;
  for (; turns < 40; turns++) {
    await page.evaluate(() => window.__beepubReaderNG.core.next());
    await page.waitForTimeout(60);
    if ((await location(page)).index !== 0) break;
  }
  const { index } = await location(page);
  expect(index).toBe(1);
  expect(turns).toBeGreaterThan(4);
});

test("a small box is left as the book made it", async ({ page }) => {
  const id = await seedFixture(page.request, BOXED_BOOK);
  await resetProgress(page.request, id);
  await openBook(page, id, {}, BOXED_BOOK);
  await goTo(page, 2);
  const badge = await page.evaluate(() => {
    const { doc } = window.__beepubReaderNG.core.getContents()[0];
    const style = doc.defaultView.getComputedStyle(doc.querySelector(".badge"));
    return [style.display, style.overflowX, style.width];
  });
  expect(badge).toEqual(["inline-block", "hidden", "36px"]);
});
