import { test, expect } from "@playwright/test";
import { ADMIN_STATE, LIBRARY_NAME, transferPanel } from "./helpers";
import {
  CB7_BOOK,
  CBR_BOOK,
  openComic,
  pagerState,
  resetProgress,
  seedFixture,
} from "./ng-helpers";

/**
 * CBR and CB7 upload: whatever the archive, a comic ends up as a CBZ does
 * (cbz-import.spec.ts) — an image book with its pages in reading order,
 * the uploaded file kept for download.
 */

test.use({ storageState: ADMIN_STATE });
test.setTimeout(60_000);

for (const { fixture, format, title, direction, pages, signature } of [
  {
    fixture: CBR_BOOK,
    format: "cbr",
    title: "雨燈街鐘錶匠 第1話",
    direction: "rtl",
    pages: 5,
    signature: "Rar!",
  },
  {
    fixture: CB7_BOOK,
    format: "cb7",
    title: "e2e-paper-kite-observatory",
    direction: "default",
    pages: 4,
    signature: "7z",
  },
]) {
  const name = format.toUpperCase();

  test(`a ${name} upload becomes an image book with ordered pages`, async ({
    page,
  }) => {
    const bookId = await seedFixture(page.request, fixture);

    const book = await (await page.request.get(`/api/books/${bookId}`)).json();
    expect(book.format).toBe(format);
    expect(book.epub_title).toBe(title);
    expect(book.is_image_book).toBe(true);
    expect(book.cover_path).not.toBeNull();

    const manifest = await (
      await page.request.get(`/api/books/${bookId}/pages`)
    ).json();
    expect(manifest.layout).toBe("pre-paginated");
    expect(manifest.direction).toBe(direction);
    expect(manifest.pages.map((p: { width: number }) => p.width)).toEqual(
      Array.from({ length: pages }, (_, i) => 310 + 10 * i),
    );

    const original = await page.request.get(`/api/books/${bookId}/original`);
    expect((await original.body()).toString("latin1")).toMatch(
      new RegExp(`^${signature}`),
    );
  });

  test(`the reader opens a ${name} on its first page`, async ({ page }) => {
    const bookId = await seedFixture(page.request, fixture);
    await resetProgress(page.request, bookId);
    await openComic(page, bookId);
    expect((await pagerState(page)).page).toBe(0);
    expect((await pagerState(page)).total).toBe(pages);
    await expect
      .poll(() =>
        page.evaluate(
          () =>
            document.querySelector<HTMLImageElement>(
              '[data-testid="image-pager"] img',
            )?.naturalWidth,
        ),
      )
      .toBe(310);
  });

  test(`the detail page offers the original ${name}`, async ({ page }) => {
    const bookId = await seedFixture(page.request, fixture);
    await page.goto(`/books/${bookId}`);
    await expect(page.getByRole("button", { name, exact: true })).toBeVisible();

    await page.getByTitle("More actions").click();
    const downloadEvent = page.waitForEvent("download");
    await page
      .getByRole("menuitem", { name: `Download original ${name}` })
      .click();
    const download = await downloadEvent;
    expect(download.suggestedFilename()).toMatch(new RegExp(`\\.${format}$`));
  });
}

test("the upload dialog takes a CBR, and says why one is refused", async ({
  page,
}) => {
  await page.goto("/libraries");
  await page.getByRole("link", { name: LIBRARY_NAME }).first().click();
  await page.getByRole("button", { name: "Add books" }).first().click();
  await page.getByRole("menuitem", { name: "Upload Books" }).click();
  const input = page.locator('input[type="file"]');
  await expect(input).toHaveAttribute(
    "accept",
    ".epub,.pdf,.mobi,.azw3,.fb2,.txt,.cbz,.cbr,.cb7,.fbz,.fb2.zip",
  );
  await input.setInputFiles({
    name: "fog-harbour.cbr",
    mimeType: "application/vnd.comicbook-rar",
    buffer: Buffer.from("not an archive"),
  });
  await page.getByRole("button", { name: "Upload 1 file(s)" }).click();
  await expect(
    transferPanel(page).getByText("The file is damaged, or of another format"),
  ).toBeVisible({
    timeout: 15_000,
  });
});

test("the reason is given in the reader's language", async ({ page }) => {
  await page.addInitScript(() =>
    localStorage.setItem("PARAGLIDE_LOCALE", "zh-Hant"),
  );
  await page.goto("/libraries");
  await page.getByRole("link", { name: LIBRARY_NAME }).first().click();
  await page.getByRole("button", { name: "新增書籍" }).first().click();
  await page.getByRole("menuitem", { name: "上傳書籍" }).click();
  await page.locator('input[type="file"]').setInputFiles({
    name: "fog-harbour.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("not a PDF"),
  });
  await page.getByRole("button", { name: "上傳 1 個檔案" }).click();
  await expect(page.getByText("檔案不是 PDF，或已損壞")).toBeVisible({
    timeout: 15_000,
  });
});
