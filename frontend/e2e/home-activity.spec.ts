import { test, expect, type Page } from "@playwright/test";
import { ADMIN_STATE } from "./helpers";

/**
 * The reading activity on the home page in the first days of a year: the
 * recent weeks a phone shows, and this week's days, are mostly of the year
 * before.
 */

test.use({ storageState: ADMIN_STATE });

const READ: Record<string, { date: string; seconds: number }[]> = {
  "2026": [
    { date: "2026-10-05", seconds: 7200 },
    { date: "2026-12-30", seconds: 1800 },
  ],
  "2027": [{ date: "2027-01-01", seconds: 1200 }],
};

/** Home on a given day, with the reading above. */
async function openHome(page: Page, day: string): Promise<string[]> {
  const asked: string[] = [];
  await page.clock.setFixedTime(new Date(`${day}T12:00:00`));
  await page.route("**/api/books/reading-activity?*", (route) => {
    const year = new URL(route.request().url()).searchParams.get("year")!;
    asked.push(year);
    return route.fulfill({ json: READ[year] ?? [] });
  });
  await page.goto("/");
  await expect(page.locator('[title^="2027-01-01"]').last()).toBeVisible();
  return asked;
}

/** A day's square; this week's days above have the same kind of title. */
const square = (page: Page, date: string) =>
  page.locator(`.aspect-square[title^="${date}"]`);

test.describe("on a phone", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("the first days of a year show 16 weeks, not one", async ({ page }) => {
    await openHome(page, "2027-01-02");

    await expect(page.locator(".aspect-square[title]")).toHaveCount(16 * 7);
    const box = (await square(page, "2027-01-01").boundingBox())!;
    expect(box.width).toBeLessThan(30);
    await expect(square(page, "2026-10-05")).toHaveAttribute("title", /2/);
    await expect(square(page, "2026-12-30")).toHaveAttribute("title", /30/);

    // The heading is the year's: 20 minutes, without the year before.
    const heading = page.getByRole("heading", { name: /2027/ });
    await expect(heading.locator("xpath=..")).toContainText("20");

    // The whole year and back.
    const toggle = page.getByRole("button", { name: /year|全年/i });
    await toggle.click();
    await expect(square(page, "2027-12-31")).toHaveCount(1);
    await expect(square(page, "2026-12-30")).toHaveCount(0);
    await page.getByRole("button", { name: /16/ }).click();
    await expect(page.locator(".aspect-square[title]")).toHaveCount(16 * 7);
    const wide = await page.evaluate(
      () => document.documentElement.scrollWidth - innerWidth,
    );
    expect(wide).toBeLessThanOrEqual(0);
  });
});

test("this week's days keep what was read before New Year", async ({
  page,
}) => {
  await openHome(page, "2027-01-02");
  const day = (date: string) =>
    page.locator(`[title^="${date}"]:not(.aspect-square)`);
  await expect(day("2026-12-30").locator("svg")).toHaveCount(1);
  await expect(day("2026-12-31").locator("svg")).toHaveCount(0);
  await expect(day("2027-01-01").locator("svg")).toHaveCount(1);
  // The wide page shows the year alone.
  await expect(square(page, "2026-12-30")).toHaveCount(0);
  await expect(page.locator(".aspect-square[title]")).toHaveCount(365);
});

test("later in the year only that year is asked for", async ({ page }) => {
  const asked = await openHome(page, "2027-06-15");
  expect(new Set(asked)).toEqual(new Set(["2027"]));
});
