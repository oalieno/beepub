import { availableParallelism } from "node:os";
import { Worker } from "node:worker_threads";
import { test, expect, type Page } from "@playwright/test";
import { ADMIN_STATE, unrouteAfterEach } from "./helpers";
import {
  FULL_PAGE_PLATES_BOOK,
  iphone,
  resetProgress,
  seedFixture,
  seedGesturesSeen,
} from "./ng-helpers";

/**
 * WebKit may take the reader's styles into a chapter some frames after
 * they were put there (styles-in-force.ts). A chapter read in between is
 * read as its book wrote it: one the reader had set vertical was laid out
 * as a horizontal one, and stayed so; one measured in between had no
 * size yet, and the reader was put in another chapter as its neighbours
 * joined it.
 *
 * It happens on a busy device over a slow connection, so that is what
 * this makes: every core has other work, and a chapter's files take their
 * time. No other browser does it.
 */

test.use({ storageState: ADMIN_STATE, ...iphone });
test.skip(
  ({ browserName }) => browserName !== "webkit",
  "only WebKit takes styles late",
);
test.setTimeout(240_000);
unrouteAfterEach();

let others: Worker[] = [];
test.beforeEach(() => {
  others = Array.from(
    { length: availableParallelism() },
    () => new Worker("for (;;);", { eval: true }),
  );
});
test.afterEach(async ({ page }) => {
  await Promise.all(others.map((worker) => worker.terminate()));
  const id = await seedFixture(page.request, FULL_PAGE_PLATES_BOOK);
  await resetProgress(page.request, id);
});

/** The chapter the reader is in, which way the strip runs, which way the
 *  text on it does, and whether the chapters on both sides have joined. */
const layout = (page: Page) =>
  page.evaluate(() => {
    const { core } = window.__beepubReaderNG;
    const texts = (core.getContents() as { doc: Document }[]).map(
      ({ doc }) =>
        doc.defaultView!.getComputedStyle(doc.body).writingMode.split("-")[0],
    );
    return {
      index: core.lastLocation.index as number,
      vertical: core.strip.vertical as boolean,
      text: [...new Set(texts)],
      joined: texts.length > 2,
    };
  });

test("on a slow phone a scrolled book runs the way it was set, and turning it leaves the reader on the page", async ({
  page,
  request,
}) => {
  const bookId = await seedFixture(request, FULL_PAGE_PLATES_BOOK);
  await seedGesturesSeen(page);
  await page.addInitScript((key) => {
    if (!localStorage.getItem(key)) localStorage.setItem(key, "vertical");
  }, `reader-writing-mode:${bookId}`);
  for (const files of ["**/content/**", "**/*.woff2"])
    await page.route(files, async (route) => {
      await new Promise((resolve) =>
        setTimeout(resolve, 250 + Math.random() * 250),
      );
      await route.continue().catch(() => {});
    });

  // Opened on each of the book's plates, turned and turned back. (A plate
  // is a chapter as short as they come: the first to be lost.)
  for (const plate of [1, 3, 5]) {
    await resetProgress(request, bookId, `epubcfi(/6/${(plate + 1) * 2}!/4)`);
    await page.goto(`/books/${bookId}/read?turn=scroll&size=24`);
    await page.waitForFunction(
      () => !!window.__beepubReaderNG?.core?.lastLocation,
      null,
      { timeout: 30_000 },
    );
    const runs = (vertical: boolean) =>
      expect
        .poll(() => layout(page), { timeout: 15_000 })
        .toEqual({
          index: plate,
          vertical,
          text: [vertical ? "vertical" : "horizontal"],
          joined: true,
        });
    await runs(true);
    for (const mode of ["horizontal", "vertical", "horizontal", "vertical"]) {
      await page.evaluate((mode) => {
        void window.__beepubReaderNG.core.setWritingMode(mode);
      }, mode);
      await runs(mode === "vertical");
    }
  }
});
