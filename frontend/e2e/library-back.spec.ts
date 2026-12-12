import { test, expect, type Page } from "@playwright/test";
import { ADMIN_STATE, LIBRARY_NAME } from "./helpers";

/**
 * Back from a book returns to the library list as it was left: the search
 * typed there, not the address the page was first opened with, and the
 * same place in the list.
 */

test.use({ storageState: ADMIN_STATE, viewport: { width: 420, height: 760 } });

const LAMP = "E2E Back Lamplighter";
const TIDE = "E2E Back Tidekeeper";

let libraryId: string;

// Paper copies, created once and found again by title after.
test.beforeEach(async ({ page }) => {
  const libraries = await (await page.request.get("/api/libraries")).json();
  libraryId = libraries.find(
    (l: { name: string }) => l.name === LIBRARY_NAME,
  ).id;
  const fillers = Array.from({ length: 12 }, (_, i) => `E2E Back Row ${i + 1}`);
  const found = await (
    await page.request.get(
      `/api/books?library=${libraryId}&search=E2E%20Back&limit=100`,
    )
  ).json();
  const have = new Set(
    found.items.map((b: { display_title: string }) => b.display_title),
  );
  for (const title of [LAMP, TIDE, ...fillers]) {
    if (have.has(title)) continue;
    const made = await page.request.post("/api/books/physical", {
      data: { library_id: libraryId, title },
    });
    expect(made.ok()).toBe(true);
  }
});

const searchBox = (page: Page) => page.getByPlaceholder(/^Search/).first();
const card = (page: Page, title: string) =>
  page.locator("main h3", { hasText: title }).first();

async function openAndReturn(page: Page, title: string) {
  await card(page, title).click();
  await expect(page).toHaveURL(/\/books\/[0-9a-f-]+$/);
  await page.getByRole("link", { name: "Back" }).first().click();
  await expect(page).toHaveURL(/\/libraries\//);
}

async function expectSearch(
  page: Page,
  query: string,
  shown: string,
  not: string,
) {
  await expect(searchBox(page)).toHaveValue(query);
  await expect(card(page, shown)).toBeVisible();
  // Nothing loaded late puts another list in its place.
  await page.waitForTimeout(800);
  await expect(searchBox(page)).toHaveValue(query);
  await expect(card(page, shown)).toBeVisible();
  await expect(card(page, not)).toHaveCount(0);
  expect(new URL(page.url()).searchParams.get("search")).toBe(query);
}

for (const where of ["every library", "one library"]) {
  const path = () =>
    `/libraries/${where === "one library" ? libraryId : "all"}`;

  test(`a search typed in ${where} is there on Back`, async ({ page }) => {
    await page.goto(path());
    await searchBox(page).fill(LAMP);
    await expect(page).toHaveURL(/search=/);
    await openAndReturn(page, LAMP);
    await expectSearch(page, LAMP, LAMP, TIDE);
  });

  test(`a new search typed over the one ${where} opened with is there on Back`, async ({
    page,
  }) => {
    await page.goto(`${path()}?search=${encodeURIComponent(LAMP)}`);
    await expect(card(page, LAMP)).toBeVisible();
    await searchBox(page).fill(TIDE);
    await openAndReturn(page, TIDE);
    await expectSearch(page, TIDE, TIDE, LAMP);

    // And again from there, with the search changed once more.
    await searchBox(page).fill(LAMP);
    await openAndReturn(page, LAMP);
    await expectSearch(page, LAMP, LAMP, TIDE);
  });

  test(`Back returns to the same place in ${where}`, async ({ page }) => {
    await page.goto(path());
    await searchBox(page).fill("E2E Back Row");
    await expect(page).toHaveURL(/search=/);
    const target = page.locator("main h3").nth(9);
    await target.scrollIntoViewIfNeeded();
    await page.waitForTimeout(300);
    const before = await page.evaluate(() => window.scrollY);
    expect(before).toBeGreaterThan(300);
    await openAndReturn(page, (await target.textContent())!.trim());
    await expect
      .poll(() => page.evaluate(() => window.scrollY))
      .toBeGreaterThan(before - 5);
    await page.waitForTimeout(800);
    expect(
      Math.abs((await page.evaluate(() => window.scrollY)) - before),
    ).toBeLessThan(5);
  });
}

test("a search is there after a reload too, and after Back from the book", async ({
  page,
}) => {
  await page.goto("/libraries/all");
  await searchBox(page).fill(TIDE);
  await expect(page).toHaveURL(/search=/);
  await card(page, TIDE).click();
  await expect(page).toHaveURL(/\/books\/[0-9a-f-]+$/);
  await page.reload();
  // The app is running again once it has fetched the book.
  await expect(page.getByRole("heading", { name: TIDE })).toBeVisible();
  await page.goBack();
  await expectSearch(page, TIDE, TIDE, LAMP);
  await page.reload();
  await expectSearch(page, TIDE, TIDE, LAMP);
});

test("after Back, a search from the search window is the one listed", async ({
  page,
}) => {
  await page.goto("/libraries/all");
  await searchBox(page).fill(LAMP);
  await expect(page).toHaveURL(/search=/);
  await openAndReturn(page, LAMP);
  await expectSearch(page, LAMP, LAMP, TIDE);

  await page.keyboard.press("ControlOrMeta+k");
  const dialog = page.getByRole("dialog");
  await dialog.locator("input").first().fill(TIDE);
  await page.keyboard.press("Enter");
  await expectSearch(page, TIDE, TIDE, LAMP);

  await page.goBack();
  await expectSearch(page, LAMP, LAMP, TIDE);
});

test("Back pressed while a reloaded book page is still starting", async ({
  page,
}) => {
  await page.goto("/libraries/all");
  await searchBox(page).fill(TIDE);
  await expect(page).toHaveURL(/search=/);
  await card(page, TIDE).click();
  await expect(page.getByRole("heading", { name: TIDE })).toBeVisible();

  // The app's code is slow to come: Back lands before any of it runs.
  let slow = true;
  await page.route(/\/_app\/immutable\/entry\//, async (route) => {
    if (slow) await new Promise((resolve) => setTimeout(resolve, 1500));
    await route.continue().catch(() => {});
  });
  await page.reload({ waitUntil: "commit" });
  await page.waitForFunction(() => document.readyState !== "loading");
  expect(
    await page.evaluate(() =>
      document.documentElement.hasAttribute("data-started"),
    ),
  ).toBe(false);
  slow = false;
  await page.evaluate(() => history.back());
  await expectSearch(page, TIDE, TIDE, LAMP);

  // The router is the one following Back from here.
  await openAndReturn(page, TIDE);
  await expectSearch(page, TIDE, TIDE, LAMP);
});
