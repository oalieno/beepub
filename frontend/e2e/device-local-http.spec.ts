import { test, expect, type Page } from "@playwright/test";
import { ADMIN, ADMIN_STATE } from "./helpers";
import { seedFixture, simulateApp, type Fixture } from "./ng-helpers";

/**
 * The app without a server, with a catalog and a sync server on the local
 * network over plain http. Both are this stack itself, whose address is a
 * local one wherever the tests run; CapacitorHttp falls back to fetch.
 */

// (The app has no service worker. A browser on localhost has one, and it
// would fetch the catalog of the last test past its route.)
test.use({ storageState: ADMIN_STATE, serviceWorkers: "block" });

const BOOK: Fixture = {
  file: "e2e-test-book.epub",
  title: "E2E Test Book",
  readyText: "",
};
const REFUSED = "http:// works on your local network only";

test.beforeEach(async ({ page }) => {
  await simulateApp(page, { localMode: "1" });
  await page.goto("/");
  await page.getByRole("link", { name: "Settings", exact: true }).click();
});

async function addCatalog(page: Page, url: string) {
  await page.getByLabel("Feed URL").fill(url);
  await page.getByLabel("Username").fill(ADMIN.username);
  await page.getByLabel("Password").fill(ADMIN.password);
  await page.getByRole("button", { name: "Save", exact: true }).click();
}

test("a catalog on the local network is added and browsed over http", async ({
  page,
  baseURL,
}) => {
  await seedFixture(page.request, BOOK);
  await page.getByRole("button", { name: "Catalogs" }).click();
  await page.getByRole("button", { name: "Add catalog" }).first().click();

  await addCatalog(page, "http://books.example/opds");
  await expect(page.getByText(REFUSED)).toBeVisible();

  const url = new URL("/opds", baseURL).toString();
  expect(url).toMatch(/^http:/);
  await addCatalog(page, url);
  await page.getByText(new URL(url).host).first().click();

  // Its own http links are kept: the search, the covers, the book.
  const search = page.getByPlaceholder("Search this catalog");
  await search.fill(BOOK.title);
  await search.press("Enter");
  const cover = page.getByAltText(BOOK.title).first();
  await expect
    .poll(() => cover.evaluate((img: HTMLImageElement) => img.naturalWidth))
    .toBeGreaterThan(1);
  await page.getByTitle("Download to this device").first().click();
  await expect(page.getByText("On this device").first()).toBeVisible();
});

test("a sync server on the local network is used over http", async ({
  page,
  baseURL,
}) => {
  await page.getByRole("button", { name: "Progress sync" }).click();
  const login = async (url: string) => {
    await page.getByLabel("Server URL").fill(url);
    await page.getByLabel("Username").fill(ADMIN.username);
    await page.getByLabel("Password").fill(ADMIN.password);
    await page.getByRole("button", { name: "Log in" }).click();
  };
  await login("http://sync.example");
  await expect(page.getByText(REFUSED)).toBeVisible();

  await login(new URL("/kosync", baseURL).toString());
  await expect(
    page.getByText(`Syncing as ${ADMIN.username} on ${new URL(baseURL!).host}`),
  ).toBeVisible();
});

test("a catalog on the internet cannot lead the app to a local address", async ({
  page,
}) => {
  const entry = (title: string, href: string) =>
    `<entry><title>${title}</title><id>${title}</id><link rel="subsection" type="application/atom+xml;profile=opds-catalog" href="${href}"/></entry>`;
  await page.route("https://books.example/opds", (route) =>
    route.fulfill({
      contentType: "application/atom+xml",
      headers: { "access-control-allow-origin": "*" },
      body: `<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>Public</title>${entry("Open shelf", "/opds/open")}${entry("Router", "http://192.168.0.1/opds")}</feed>`,
    }),
  );
  await page.getByRole("button", { name: "Catalogs" }).click();
  await page.getByRole("button", { name: "Add catalog" }).first().click();
  await page.getByLabel("Feed URL").fill("https://books.example/opds");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await page.getByText("books.example").first().click();
  await expect(page.getByText("Open shelf")).toBeVisible();
  await expect(page.getByText("Router")).toHaveCount(0);
});
