import {
  test,
  expect,
  request,
  type APIRequestContext,
  type Browser,
  type Page,
} from "@playwright/test";
import { ADMIN } from "./helpers";

/**
 * Changing a password, and having it reset by an admin: this browser goes
 * on, everything else that was opened with the old one ends. With an
 * account made for each test.
 */

const OLD = "the-old-password-1";
const NEW = "the-new-password-2";

// Signing in is limited per address, and these tests do it often: each
// session says it comes from an address of its own.
let session = 0;
const address = () => ({
  "X-Forwarded-For": `203.0.113.${(session = (session + 1) % 250)}`,
});

let admin: APIRequestContext;
let user: { id: string; username: string };

test.beforeAll(async ({ baseURL }) => {
  const anon = await request.newContext({
    baseURL,
    extraHTTPHeaders: address(),
  });
  const login = await anon.post("/api/auth/login", { form: ADMIN });
  expect(login.ok()).toBe(true);
  const { access_token } = await login.json();
  await anon.dispose();
  admin = await request.newContext({
    baseURL,
    extraHTTPHeaders: { Authorization: `Bearer ${access_token}` },
  });
});
test.afterAll(async () => admin.dispose());

test.beforeEach(async () => {
  const username = `e2e-password-${Date.now().toString(36)}`;
  const made = await admin.post("/api/admin/users", {
    data: { username, password: OLD },
  });
  expect(made.ok()).toBe(true);
  user = await made.json();
});
test.afterEach(async () => {
  await admin.delete(`/api/admin/users/${user.id}`);
});

async function signIn(browser: Browser, password = OLD, who = user.username) {
  const context = await browser.newContext({
    storageState: { cookies: [], origins: [] },
    extraHTTPHeaders: address(),
  });
  const page = await context.newPage();
  await page.goto("/login");
  await page.locator("#username").fill(who);
  await page.locator("#password").fill(password);
  await page.getByRole("button", { name: "Login", exact: true }).click();
  await expect(page).toHaveURL("/");
  return { context, page };
}

async function newToken(page: Page, name: string): Promise<string> {
  const made = await page.request.post("/api/tokens", { data: { name } });
  expect(made.ok()).toBe(true);
  return (await made.json()).token;
}

async function tokenWorks(baseURL: string, token: string): Promise<boolean> {
  const assistant = await request.newContext({ baseURL });
  const answer = await assistant.get("/api/tokens/verify", {
    headers: { Authorization: `Bearer ${token}` },
  });
  await assistant.dispose();
  return answer.ok();
}

async function openTheForm(page: Page) {
  const listed = page.waitForResponse((r) => r.url().endsWith("/api/tokens"));
  await page
    .getByRole("button", { name: "Change Password", exact: true })
    .click();
  await listed;
}

async function change(page: Page) {
  await page.locator("#current-pw").fill(OLD);
  await page.locator("#new-pw").fill(NEW);
  await page.locator("#confirm-pw").fill(NEW);
  await page.locator("#confirm-pw").press("Enter");
  await expect(page.getByText("Password changed successfully")).toBeVisible();
}

test("this browser stays signed in, and every other one is signed out", async ({
  browser,
  baseURL,
}) => {
  const here = await signIn(browser);
  const elsewhere = await signIn(browser);
  const tokens = [
    await newToken(here.page, "one"),
    await newToken(here.page, "two"),
  ];
  const otherTab = await here.context.newPage();
  await otherTab.goto("/libraries");

  await here.page.goto("/profile");
  await openTheForm(here.page);
  const revoke = here.page.getByRole("checkbox", {
    name: "Also revoke my 2 API tokens",
  });
  await expect(revoke).toBeChecked();
  await change(here.page);

  // This tab, its reload, and the other tab.
  await here.page.reload();
  await expect(here.page).toHaveURL("/profile");
  await otherTab.goto("/profile");
  await expect(otherTab).toHaveURL("/profile");

  await elsewhere.page.goto("/profile");
  await expect(elsewhere.page).toHaveURL(/\/login/);
  for (const token of tokens)
    expect(await tokenWorks(baseURL!, token)).toBe(false);

  await here.context.close();
  await elsewhere.context.close();
});

test("API tokens are kept when the box is cleared", async ({
  browser,
  baseURL,
}) => {
  const { context, page } = await signIn(browser);
  const token = await newToken(page, "assistant");
  await page.goto("/profile");
  await openTheForm(page);
  await page
    .getByRole("checkbox", { name: "Also revoke my API token" })
    .uncheck();
  await change(page);
  expect(await tokenWorks(baseURL!, token)).toBe(true);

  await page.getByRole("button", { name: "API Tokens" }).click();
  await expect(page.getByText("assistant", { exact: true })).toBeVisible();
  await context.close();
});

test("nothing is said about API tokens to somebody who has none", async ({
  browser,
}) => {
  const { context, page } = await signIn(browser);
  await page.goto("/profile");
  await openTheForm(page);
  await expect(page.locator("#current-pw")).toBeVisible();
  await expect(page.getByRole("checkbox")).toHaveCount(0);
  await context.close();
});

test("a reset by an admin says what it ends, and ends it", async ({
  browser,
  baseURL,
}) => {
  const theirs = await signIn(browser);
  const token = await newToken(theirs.page, "assistant");

  const { context, page } = await signIn(
    browser,
    ADMIN.password,
    ADMIN.username,
  );
  await page.goto(`/admin/users/${user.id}`);
  await page.getByRole("button", { name: "Reset Password" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("signed out on every device");
  await expect(dialog).toContainText("API tokens");
  await dialog.locator("#reset-password").fill(NEW);
  await dialog.getByRole("button", { name: "Reset Password" }).click();
  await expect(dialog).toBeHidden();

  await theirs.page.goto("/profile");
  await expect(theirs.page).toHaveURL(/\/login/);
  expect(await tokenWorks(baseURL!, token)).toBe(false);
  await theirs.context.close();
  await (await signIn(browser, NEW)).context.close();
  await context.close();
});

test("wrong guesses made elsewhere do not lock this browser out", async ({
  browser,
  baseURL,
}) => {
  const { context, page } = await signIn(browser);
  await page.request.post("/api/auth/logout");

  const stranger = await request.newContext({ baseURL });
  for (let n = 0; n < 10; n++) {
    const answer = await stranger.get("/opds", {
      headers: {
        Authorization: `Basic ${btoa(`${user.username}:guess-${n}`)}`,
      },
    });
    expect(answer.status()).toBe(401);
  }
  const locked = await stranger.post("/api/auth/login", {
    form: { username: user.username, password: OLD },
    headers: address(),
  });
  expect(locked.status()).toBe(429);
  await stranger.dispose();

  await page.goto("/login");
  await page.locator("#username").fill(user.username);
  await page.locator("#password").fill(OLD);
  await page.getByRole("button", { name: "Login", exact: true }).click();
  await expect(page).toHaveURL("/");
  await context.close();
});
