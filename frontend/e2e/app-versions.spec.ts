import { test, expect, type Page } from "@playwright/test";
import { ADMIN } from "./helpers";
import { simulateApp } from "./ng-helpers";

/**
 * The app and a server whose versions do not go together. The app is
 * simulated (Capacitor reads `CapacitorCustomPlatform`), and so is what
 * the server says of its version.
 */
test.use({
  storageState: { cookies: [], origins: [] },
  viewport: { width: 390, height: 844 },
});

/** What /api/health answers from now on. */
async function serverSays(page: Page) {
  const health: Record<string, string> = { status: "ok", version: "0.18.0" };
  await page.route("**/api/health", (route) => route.fulfill({ json: health }));
  return health;
}

test("a server too old for the app is not connected to", async ({
  page,
  baseURL,
}) => {
  await simulateApp(page, {});
  const health = await serverSays(page);
  health.version = "0.17.0";

  await page.goto("/setup");
  await page.locator("#server-url").fill(baseURL!);
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByText(/needs BeePub server 0\.18\.0/)).toContainText(
    "the server runs 0.17.0",
  );
  expect(
    await page.evaluate(() => localStorage.getItem("serverUrl")),
  ).toBeNull();

  health.version = "0.18.0";
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page).toHaveURL(/\/login/);
});

test("an app too old for its server says so until one is updated", async ({
  page,
  baseURL,
}) => {
  await simulateApp(page, { serverUrl: baseURL!.replace(/\/$/, "") });
  const health = await serverSays(page);

  await page.goto("/login");
  await page.locator("#username").fill(ADMIN.username);
  await page.locator("#password").fill(ADMIN.password);
  await page.getByRole("button", { name: "Login", exact: true }).click();
  await expect(page).toHaveURL("/");
  await expect(page.getByRole("navigation").first()).toBeVisible();

  health.min_app_version = "99.0";
  await page.reload();
  await expect(
    page.getByRole("heading", { name: "The app needs an update" }),
  ).toBeVisible();
  await expect(page.getByText(/needs app version 99\.0/)).toBeVisible();

  health.min_app_version = "1.0";
  await page.getByRole("button", { name: "Check again" }).click();
  await expect(
    page.getByRole("heading", { name: "The app needs an update" }),
  ).toBeHidden();
  await expect(page.getByRole("navigation").first()).toBeVisible();
});
