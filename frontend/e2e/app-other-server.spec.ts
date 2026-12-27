import { test, expect, type Request } from "@playwright/test";
import { ADMIN } from "./helpers";

/**
 * The app, connected to another server: its login ends at the old one and
 * is never sent to the new one. The app is simulated (Capacitor reads
 * `CapacitorCustomPlatform`), and so is the other server.
 */
const OTHER = "https://other.example";

test.use({ storageState: { cookies: [], origins: [] } });

test("the login of one server is not sent to another", async ({
  page,
  baseURL,
}) => {
  const home = baseURL!.replace(/\/$/, "");
  await page.addInitScript((origin) => {
    (
      window as unknown as { CapacitorCustomPlatform: { name: string } }
    ).CapacitorCustomPlatform = { name: "ios" };
    if (!localStorage.getItem("serverUrl"))
      localStorage.setItem("serverUrl", origin);
  }, home);

  const cors = {
    "Access-Control-Allow-Origin": home,
    "Access-Control-Allow-Credentials": "true",
    "Access-Control-Allow-Headers": "authorization,x-refresh-token",
  };
  const other: Request[] = [];
  await page.route(`${OTHER}/**`, (route) => {
    const request = route.request();
    if (request.method() === "OPTIONS")
      return route.fulfill({ status: 204, headers: cors });
    other.push(request);
    return route.fulfill({
      status: 401,
      headers: cors,
      json: { detail: "Could not validate credentials" },
    });
  });

  await page.goto("/login");
  await page.locator("#username").fill(ADMIN.username);
  await page.locator("#password").fill(ADMIN.password);
  await page.getByRole("button", { name: "Login", exact: true }).click();
  await expect(page).toHaveURL("/");
  const { access, refresh } = await page.evaluate(() =>
    JSON.parse(localStorage.getItem("login")!),
  );

  await page.goto("/setup");
  await page.locator("#server-url").fill(OTHER);
  const signedOut = page.waitForRequest(`${home}/api/auth/logout`);
  await page.getByRole("button", { name: "Connect" }).click();
  const headers = await (await signedOut).allHeaders();
  expect(headers.authorization).toBe(`Bearer ${access}`);
  expect(headers["x-refresh-token"]).toBe(refresh);

  await expect(page).toHaveURL(/\/login/);
  await expect(page.locator("#username")).toBeVisible();
  expect(other.length).toBeGreaterThan(1);
  for (const request of other) {
    const sent = JSON.stringify(await request.allHeaders());
    expect(sent).not.toContain(access);
    expect(sent).not.toContain(refresh);
  }
  expect(await page.evaluate(() => localStorage.getItem("login"))).toBeNull();

  // The server ended it, not only the app.
  const renewed = await page.request.post(`${home}/api/auth/refresh`, {
    headers: { "X-Refresh-Token": refresh },
  });
  expect(renewed.status()).toBe(401);
});
