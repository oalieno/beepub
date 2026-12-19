import { test, expect, type Page } from "@playwright/test";
import { ADMIN_STATE } from "./helpers";
import { simulateApp } from "./ng-helpers";

/**
 * Support and the privacy policy, in the settings of the app — with a
 * server and without one. The App Store asks for the policy inside the
 * app; a server's own web pages do not carry it.
 */

test.use({ storageState: ADMIN_STATE });

async function expectLinks(page: Page, site: string, names: string[]) {
  for (const [i, path] of ["/support/", "/privacy/"].entries()) {
    const link = page.getByRole("link", { name: names[i], exact: true });
    await expect(link).toHaveAttribute("href", site + path);
    await expect(link).toHaveAttribute("target", "_blank");
  }
}

test("the app's settings lead to support and the privacy policy", async ({
  page,
  baseURL,
}) => {
  await simulateApp(page, { serverUrl: baseURL!.replace(/\/$/, "") });
  await page.goto("/profile");
  await expectLinks(page, "https://beepub.app", ["Support", "Privacy policy"]);
});

test("so do the settings of the app without a server", async ({ page }) => {
  await simulateApp(page, { localMode: "1" });
  await page.goto("/");
  await page.getByRole("link", { name: "Settings", exact: true }).click();
  await page.waitForURL(/\/local\/settings$/);
  await expectLinks(page, "https://beepub.app", ["Support", "Privacy policy"]);
});

test("a Chinese interface opens the Chinese pages", async ({
  page,
  baseURL,
}) => {
  await simulateApp(page, { serverUrl: baseURL!.replace(/\/$/, "") });
  await page
    .context()
    .addCookies([
      { name: "PARAGLIDE_LOCALE", value: "zh-Hant", url: baseURL! },
    ]);
  await page.goto("/profile");
  await expectLinks(page, "https://beepub.app/zh-tw", ["支援", "隱私權政策"]);
});

test("the web pages of a server do not have them", async ({ page }) => {
  await page.goto("/profile");
  await expect(page.getByRole("button", { name: "Logout" })).toBeVisible();
  await expect(page.locator('a[href*="beepub.app"]')).toHaveCount(0);
});
