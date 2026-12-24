import { test, expect, type Page, type Request } from "@playwright/test";
import { ADMIN_STATE } from "./helpers";
import {
  CBZ_BOOK,
  openBook,
  openComic,
  pagerState,
  resetProgress,
  seedBook,
  seedFixture,
} from "./ng-helpers";

/**
 * One book on two screens. A position is the text a page starts with, and
 * a page starts elsewhere on a screen of another size: at or before the
 * place that was saved. Opening a book is not moving in it — were it saved,
 * the position would walk backwards a little with every device the book is
 * opened on.
 */

test.use({ storageState: ADMIN_STATE });
test.setTimeout(90_000);

const PHONE = { width: 390, height: 700 };
const TABLET = { width: 834, height: 1112 };

const startCfi = (page: Page) =>
  page.evaluate(
    () => window.__beepubReaderNG.core.lastLocation.startCfi as string,
  );

async function progress(page: Page, bookId: string) {
  const row = await (
    await page.request.get(`/api/books/${bookId}/progress`)
  ).json();
  return { cfi: row.cfi as string, at: row.last_read_at as string };
}

/** Leave by the reader's own way back, which saves on the way out where
 *  there is something to save. Resolves, once that has been answered, to
 *  how many saves went out. */
async function leave(page: Page) {
  const saves: Request[] = [];
  const note = (r: Request) => {
    if (r.method() === "PUT" && r.url().endsWith("/progress")) saves.push(r);
  };
  page.on("request", note);
  await page
    .getByLabel(/^(Go back|Back to book detail)$/)
    .locator("visible=true")
    .first()
    .click();
  await page.waitForURL((url) => !url.pathname.endsWith("/read"));
  await expect(page.getByTestId("ng-chrome")).toHaveCount(0);
  // (The parting save goes out as the reader is taken down: before this.)
  await page.evaluate(() => fetch("/api/health"));
  page.off("request", note);
  await Promise.all(saves.map((r) => r.response()));
  return saves.length;
}

/** Read to a place on the phone that the tablet's page starts before. */
async function readOnPhone(page: Page, bookId: string) {
  await page.setViewportSize(PHONE);
  await openBook(page, bookId);
  for (let i = 0; i < 4; i++) {
    await page.evaluate(() => window.__beepubReaderNG.core.next());
    await page.waitForTimeout(250);
  }
  const place = await startCfi(page);
  await expect
    .poll(async () => (await progress(page, bookId)).cfi, { timeout: 10_000 })
    .toBe(place);
  await leave(page);
  return place;
}

test.afterEach(async ({ page }) => {
  await resetProgress(page.request, await seedBook(page.request));
});

test("opening a book on one screen after another leaves the position where it was read", async ({
  page,
}) => {
  const bookId = await seedBook(page.request);
  const place = await readOnPhone(page, bookId);
  const saved = await progress(page, bookId);
  expect(saved.cfi).toBe(place);

  for (const screen of [TABLET, PHONE, TABLET, PHONE]) {
    await page.setViewportSize(screen);
    await openBook(page, bookId, { restore: "1" });
    // The case in hand: the tablet's page starts before the place.
    if (screen === TABLET) expect(await startCfi(page)).not.toBe(place);
    else expect(await startCfi(page)).toBe(place);
    expect(await leave(page)).toBe(0);
    expect(await progress(page, bookId)).toEqual(saved);
  }

  // Closed by leaving the site, after the layout changed under the page:
  // still no move.
  await page.setViewportSize(TABLET);
  await openBook(page, bookId, { restore: "1" });
  await page.setViewportSize({ width: TABLET.height, height: TABLET.width });
  await page.waitForTimeout(2600); // (past the reader's debounced save)
  await page.goto("/");
  await page.waitForLoadState("networkidle");
  expect(await progress(page, bookId)).toEqual(saved);

  // A page turned is one.
  await page.setViewportSize(TABLET);
  await openBook(page, bookId, { restore: "1" });
  await page.evaluate(() => window.__beepubReaderNG.core.next());
  await expect.poll(() => startCfi(page)).not.toBe(place);
  const turned = await startCfi(page);
  await leave(page);
  await expect
    .poll(async () => (await progress(page, bookId)).cfi)
    .toBe(turned);
});

test("the way back from a visit is no move either", async ({ page }) => {
  const bookId = await seedBook(page.request);
  await readOnPhone(page, bookId);
  const saved = await progress(page, bookId);

  await page.setViewportSize(TABLET);
  await openBook(page, bookId, { cfi: "epubcfi(/6/2!/4/4,/1:13,/1:22)" });
  const visit = await startCfi(page);
  const pill = page.getByTestId("ng-peek-return");
  await pill.click();
  await expect(pill).toBeHidden();
  await expect.poll(() => startCfi(page)).not.toBe(visit);
  await page.waitForTimeout(2600); // (past the reader's debounced save)
  expect(await leave(page)).toBe(0);
  expect(await progress(page, bookId)).toEqual(saved);
});

test("a position the server never got is sent though nobody moved", async ({
  page,
}) => {
  const bookId = await seedBook(page.request);
  const place = await readOnPhone(page, bookId);
  // As if the saves had not gone through: the server has the first page,
  // and cannot be asked when the book opens again.
  await resetProgress(page.request, bookId);
  const path = `**/api/books/${bookId}/progress`;
  await page.route(path, (route) =>
    route.request().method() === "GET" ? route.abort() : route.continue(),
  );
  await openBook(page, bookId, { restore: "1" });
  expect(await startCfi(page)).toBe(place);
  await leave(page);
  await expect.poll(async () => (await progress(page, bookId)).cfi).toBe(place);
});

test("a comic opened in pairs keeps the page it was read to", async ({
  page,
}) => {
  const bookId = await seedFixture(page.request, CBZ_BOOK);
  try {
    await openComic(page, bookId);
    await page.evaluate(() => window.__beepubReaderNG.pager.goTo(2));
    const third = (await pagerState(page)).cfi;
    await expect
      .poll(async () => (await progress(page, bookId)).cfi, { timeout: 10_000 })
      .toBe(third);
    await leave(page);
    const saved = await progress(page, bookId);

    // Pages two and three share the screen: the second is its first.
    await page.evaluate(() =>
      localStorage.setItem("reader-pager-mode", "double"),
    );
    await openComic(page, bookId);
    expect((await pagerState(page)).shown).toEqual([2, 1]);
    expect(await leave(page)).toBe(0);
    expect(await progress(page, bookId)).toEqual(saved);

    await openComic(page, bookId);
    await page.evaluate(() => window.__beepubReaderNG.pager.next());
    const fourth = (await pagerState(page)).cfi;
    await leave(page);
    await expect
      .poll(async () => (await progress(page, bookId)).cfi)
      .toBe(fourth);
  } finally {
    await page.evaluate(() => localStorage.removeItem("reader-pager-mode"));
  }
});
