import { test, expect, type Page } from "@playwright/test";
import { ADMIN_STATE } from "./helpers";
import { clickInSection, FB2_BOOK, openBook, seedFixture } from "./ng-helpers";

/**
 * FB2 upload: the file is converted to an EPUB at ingest, with its
 * chapters, its pictures and its notes, and is kept for download.
 */

test.use({ storageState: ADMIN_STATE });
test.setTimeout(60_000);

const chrome = (page: Page) => page.getByTestId("ng-chrome");

test("a zipped FB2 opens with its chapters, pictures and notes", async ({
  page,
}) => {
  const bookId = await seedFixture(page.request, FB2_BOOK);
  const book = await (await page.request.get(`/api/books/${bookId}`)).json();
  expect(book.format).toBe("fb2");
  expect(book.epub_title).toBe(FB2_BOOK.title);
  expect(book.epub_authors).toEqual(["Нина Львовна Ветрова"]);
  expect(book.cover_path).not.toBeNull();

  await openBook(page, bookId, {}, FB2_BOOK);
  await page.getByRole("button", { name: "Table of Contents" }).click();
  const contents = page.getByRole("dialog", { name: "Table of Contents" });
  await contents.getByRole("button", { name: "Глава вторая. Карта" }).click();
  await expect(contents).toBeHidden();
  await expect(chrome(page)).toContainText("Глава вторая. Карта");

  await expect
    .poll(() =>
      page.evaluate(() => {
        const doc = window.__beepubReaderNG.core.getContents()[0]
          .doc as Document;
        const img = doc.images[0];
        return !!img && img.complete && img.naturalWidth > 0;
      }),
    )
    .toBe(true);

  await clickInSection(page, ".noteref");
  await expect(page.locator(".footnote-content")).toContainText(
    "Карту начертили до постройки",
  );
});

test("the detail page offers the original FB2", async ({ page }) => {
  const bookId = await seedFixture(page.request, FB2_BOOK);
  await page.goto(`/books/${bookId}`);
  await expect(
    page.getByRole("button", { name: "Imported from FB2" }),
  ).toBeVisible();

  await page.getByTitle("More actions").click();
  const downloadEvent = page.waitForEvent("download");
  await page.getByRole("menuitem", { name: "Download original FB2" }).click();
  expect((await downloadEvent).suggestedFilename()).toMatch(/\.fbz$/);
});
