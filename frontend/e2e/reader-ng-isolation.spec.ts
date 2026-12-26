import { test, expect, type Page } from "@playwright/test";
import { ADMIN_STATE, unrouteAfterEach } from "./helpers";
import {
  NINE_CHAPTERS_BOOK,
  openBook,
  resetProgress,
  seedFixture,
} from "./ng-helpers";

/**
 * What stands between a book and the app, layer by layer: each has to
 * hold when the others are not there. (That a script in an ordinary book
 * does not run, with all of them in place: reader-ng-inert.spec.ts. The
 * server's part: backend/tests/integration/test_book_content_headers.py.)
 */

test.use({ storageState: ADMIN_STATE });
test.setTimeout(120_000);
unrouteAfterEach();

const SVG = "http://www.w3.org/2000/svg";
const SVG_TYPE = "image/svg+xml";
const JS = "window.top.__ran = 1";
const SCRIPT = `<script>${JS}</script>`;
const svg = (body: string) => `<svg xmlns="${SVG}">${body}</svg>`;

const ran = (page: Page) =>
  page.evaluate(() => (window as { __ran?: number }).__ran ?? null);

test("the app's policy reaches a book's page", async ({ page }) => {
  await page.route("**/api/books/x/content/a.js", (route) =>
    route.fulfill({
      contentType: "text/javascript",
      body: "window.top.__ran = 'file'",
    }),
  );
  await page.goto("/");
  for (const [type, text] of [
    [
      "text/html",
      `<p onclick="${JS}">x</p>${SCRIPT}<img src="x" onerror="${JS}">`,
    ],
    // A book's own file, by its address on this site.
    ["text/html", `<script src="ORIGIN/api/books/x/content/a.js"></script>`],
    [SVG_TYPE, svg(SCRIPT)],
  ]) {
    await page.evaluate(
      async ([type, text]) => {
        const frame = document.createElement("iframe");
        frame.setAttribute("sandbox", "allow-same-origin allow-scripts");
        const body = text.replace("ORIGIN", location.origin);
        frame.src = URL.createObjectURL(new Blob([body], { type }));
        document.body.append(frame);
        await new Promise((r) => (frame.onload = r));
        frame.contentDocument?.querySelector("p")?.click();
        await new Promise((r) => setTimeout(r, 300));
      },
      [type, text],
    );
    expect(await ran(page), text).toBe(null);
  }
});

test("the app keeps to its own policy", async ({ page, request }) => {
  const bookId = await seedFixture(request, NINE_CHAPTERS_BOOK);
  await page.addInitScript(() => {
    document.addEventListener("securitypolicyviolation", (event) =>
      ((window as { __broken?: string[] }).__broken ??= []).push(
        `${event.violatedDirective} ${event.blockedURI} ${event.sourceFile}:${event.lineNumber}`,
      ),
    );
  });
  for (const path of ["/", "/libraries", `/books/${bookId}`, "/settings"]) {
    const response = await page.goto(path);
    expect(response?.headers()["content-security-policy"], path).toContain(
      "'strict-dynamic'",
    );
    await expect(page.locator("html[data-started]"), path).toBeAttached();
    await page.waitForLoadState("networkidle");
    expect(
      await page.evaluate(
        () => (window as { __broken?: string[] }).__broken ?? [],
      ),
      path,
    ).toEqual([]);
  }
});

for (const turn of ["instant", "slide", "scroll"])
  test(`a book's frame allows no scripts (${turn})`, async ({
    page,
    request,
    browserName,
  }) => {
    const bookId = await seedFixture(request, NINE_CHAPTERS_BOOK);
    await resetProgress(request, bookId);
    await openBook(page, bookId, { turn }, NINE_CHAPTERS_BOOK);
    const sandbox = await page.evaluate(() =>
      window.__beepubReaderNG.core
        .getContents()[0]
        .doc.defaultView.frameElement.getAttribute("sandbox"),
    );
    // (WebKit would not call the reader's own listeners: frame-sandbox.ts.)
    expect(sandbox).toBe(
      browserName === "webkit"
        ? "allow-same-origin allow-scripts"
        : "allow-same-origin",
    );
  });
