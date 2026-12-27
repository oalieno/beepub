import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { test, expect, type Page } from "@playwright/test";
import { ADMIN, LIBRARY_NAME, transferPanel } from "./helpers";

/**
 * An upload started after the login has run out. The server says so (401)
 * without waiting for the file, while the browser is still sending it; the
 * page has to hear that — and not take it for a lost connection — renew the
 * login, and send the file again.
 *
 * Whether a browser reads an answer that comes this early is up to the
 * browser, and depends on how long the rest takes to send. For a run that
 * says something about large books:
 *
 *   UPLOAD_MB=200 pnpm exec playwright test upload-login-expired
 *   UPLOAD_MB=200 UPLOAD_RATE=4 pnpm exec playwright test upload-login-expired
 *
 * (UPLOAD_RATE: MB per second, Chromium only.)
 */
const SIZE = Number(process.env.UPLOAD_MB ?? 20) * 1024 * 1024;
const RATE = Number(process.env.UPLOAD_RATE ?? 0) * 1024 * 1024;

const FIXTURE = path.join(
  path.dirname(fileURLToPath(import.meta.url)),
  "fixtures",
  "e2e-test-book.epub",
);

/** The fixture book made large. (A ZIP may have anything in front of it.) */
function largeBook(file: string): void {
  const book = fs.readFileSync(FIXTURE);
  const padding = Buffer.alloc(1024 * 1024);
  const out = fs.openSync(file, "w");
  for (let left = SIZE - book.length; left > 0; left -= padding.length) {
    fs.writeSync(out, padding, 0, Math.min(left, padding.length));
  }
  fs.writeSync(out, book);
  fs.closeSync(out);
}

async function chooseUpload(page: Page, file: string): Promise<void> {
  await page.goto("/libraries");
  await page.getByRole("link", { name: LIBRARY_NAME }).first().click();
  await expect(page).toHaveURL(/\/libraries\/[0-9a-f-]+$/);
  await page.getByRole("button", { name: "Add books" }).first().click();
  await page.getByRole("menuitem", { name: "Upload Books" }).click();
  await page.locator('input[type="file"]').setInputFiles(file);
  await expect(page.getByRole("dialog").getByText(/\.epub$/)).toBeVisible();
}

// A session of its own: the shared one has no refresh cookie.
test.use({ storageState: { cookies: [], origins: [] } });

for (const [what, expire] of [
  [
    "gone from the browser",
    (page: Page) => page.context().clearCookies({ name: "token" }),
  ],
  [
    "still sent, and no longer good",
    async (page: Page) => {
      const cookies = await page.context().cookies();
      const token = cookies.find((c) => c.name === "token")!;
      await page.context().addCookies([{ ...token, value: "run-out" }]);
    },
  ],
] as const) {
  test(`an upload whose access token is ${what} is sent again`, async ({
    page,
    browserName,
  }, testInfo) => {
    test.setTimeout(120_000 + (RATE ? (3 * SIZE * 1000) / RATE : 0));
    const file = testInfo.outputPath("large.epub");
    largeBook(file);

    await page.goto("/login");
    await page.locator("#username").fill(ADMIN.username);
    await page.locator("#password").fill(ADMIN.password);
    await page.getByRole("button", { name: "Login", exact: true }).click();
    await expect(page).toHaveURL("/");
    await chooseUpload(page, file);

    if (RATE && browserName === "chromium") {
      const cdp = await page.context().newCDPSession(page);
      await cdp.send("Network.emulateNetworkConditions", {
        offline: false,
        latency: 0,
        downloadThroughput: -1,
        uploadThroughput: RATE,
      });
    }

    // What became of each request that matters, in order.
    const seen: string[] = [];
    let bookId: string | null = null;
    const name = (url: string) => new URL(url).pathname;
    const watched = (url: string) =>
      ["/api/books", "/api/auth/refresh"].includes(name(url));
    page.on("response", async (response) => {
      const request = response.request();
      if (request.method() !== "POST" || !watched(request.url())) return;
      seen.push(`${name(request.url())} ${response.status()}`);
      if (response.status() === 201) bookId = (await response.json()).id;
    });
    page.on("requestfailed", (request) => {
      if (request.method() !== "POST" || !watched(request.url())) return;
      seen.push(`${name(request.url())} ${request.failure()?.errorText}`);
    });

    await expire(page);
    try {
      await page.getByRole("button", { name: "Upload 1 file(s)" }).click();
      await expect
        .poll(() => seen, { timeout: testInfo.timeout - 30_000 })
        .toEqual(["/api/books 401", "/api/auth/refresh 200", "/api/books 201"]);
      await expect(
        transferPanel(page).getByText("Uploaded", { exact: true }),
      ).toBeVisible();
    } finally {
      fs.rmSync(file, { force: true });
      if (bookId) await page.request.delete(`/api/books/${bookId}`);
    }
  });
}
