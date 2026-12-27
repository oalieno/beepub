import { test, expect, type APIRequestContext } from "@playwright/test";
import { ADMIN, ADMIN_STATE, transferPanel } from "./helpers";
import { seedFixture, type Fixture } from "./ng-helpers";

/**
 * The server library's OPDS catalogs, on the web. The "remote" catalog is
 * this stack's own OPDS feed, which the backend reaches over the docker
 * network at http://nginx/opds/ — plain http, Basic auth, on a private
 * address: the home-network case the feature is for. The server connects to
 * such an address only once its host is on the admins' list.
 */

test.use({ storageState: ADMIN_STATE });

const NAME = "E2E Loopback Catalog";
// A fixture whose feed entry carries a cover.
const BOOK: Fixture = {
  file: "e2e-test-book.epub",
  title: "E2E Test Book",
  readyText: "",
};

const URL = "http://nginx/opds/";

async function removeCatalog(request: APIRequestContext) {
  const catalogs: { id: string; name: string }[] = await (
    await request.get("/api/opds-catalogs")
  ).json();
  for (const c of catalogs.filter((c) => c.name === NAME))
    await request.delete(`/api/opds-catalogs/${c.id}`);
}

const ALLOWED = "/api/admin/outbound/allowed";

async function allowHost(request: APIRequestContext, allowed: boolean) {
  const changed = allowed
    ? await request.post(ALLOWED, { data: { entry: "nginx" } })
    : await request.delete(`${ALLOWED}?entry=nginx`);
  expect(changed.ok()).toBeTruthy();
}

// (A catalog cannot be saved before its host is allowed.)
async function resetCatalog(request: APIRequestContext): Promise<string> {
  await allowHost(request, true);
  await removeCatalog(request);
  const created = await request.post("/api/opds-catalogs", {
    data: {
      name: NAME,
      url: URL,
      username: ADMIN.username,
      password: ADMIN.password,
    },
  });
  expect(created.ok()).toBeTruthy();
  return (await created.json()).id;
}

test("browse a server catalog and import a book the server already has", async ({
  page,
}) => {
  await seedFixture(page.request, BOOK);
  const catalogId = await resetCatalog(page.request);

  await page.goto("/catalogs");
  await page.getByText(NAME).click();
  await expect(page).toHaveURL(`/catalogs/${catalogId}`);

  const search = page.getByPlaceholder("Search this catalog");
  await search.fill(BOOK.title);
  await search.press("Enter");
  // The cover comes through the server, credentials and all.
  const cover = page.getByAltText(BOOK.title).first();
  await expect(cover).toBeVisible();
  await expect
    .poll(() => cover.evaluate((img: HTMLImageElement) => img.naturalWidth))
    .toBeGreaterThan(1);

  await expect(page.getByLabel("Import into")).toContainText(/.+/);
  await page.getByTitle("Import into the library").first().click();
  // Same file, same digest: linked to the existing book, not a copy — and
  // the card says so, not only a toast at the screen's edge.
  const outcome = page.getByRole("link", {
    name: "Already in your libraries — open",
  });
  await expect(outcome.first()).toBeVisible({ timeout: 30_000 });
  // The transfer panel keeps the outcome after leaving the catalog, and
  // its row opens the book.
  const row = transferPanel(page).getByRole("listitem").filter({
    hasText: BOOK.title,
  });
  await expect(row.getByText("Already there")).toBeVisible();
  // In-app navigation: a reload would start a fresh app, panel and all.
  await page.getByRole("link", { name: "Shelves" }).first().click();
  await expect(page).toHaveURL(/\/bookshelves/);
  await expect(row.getByText("Already there")).toBeVisible();
  await row.getByRole("button", { name: BOOK.title }).first().click();
  await expect(page).toHaveURL(/\/books\/[0-9a-f-]+$/);
  // The reader never shows it.
  await page
    .getByRole("button", { name: /Start Reading|Continue Reading/ })
    .first()
    .click();
  await expect(page).toHaveURL(/\/read$/);
  await expect(transferPanel(page)).toHaveCount(0);
});

test("a full page of covers from the server's own catalog loads", async ({
  page,
}) => {
  // Every cover is a proxied request back into this server, whose OPDS
  // auth needs a database connection too: holding one per waiting proxy
  // request used to drain the pool and time everything out.
  const catalogId = await resetCatalog(page.request);
  await page.goto(`/catalogs/${catalogId}`);
  await page.getByText("All books").click();
  // Feeds on the catalog's own host are named by path.
  await expect(page).toHaveURL(
    `/catalogs/${catalogId}?feed=${encodeURIComponent("/opds/all")}`,
  );
  // Every cover on the page loads (however many books the database has).
  await expect
    .poll(
      () =>
        page.evaluate(() => {
          const imgs = [...document.querySelectorAll("main img")];
          return (
            imgs.length > 0 &&
            // A broken image has no width; a fixture's 1×1 cover is
            // still a cover that loaded.
            imgs.every(
              (img) =>
                (img as HTMLImageElement).complete &&
                (img as HTMLImageElement).naturalWidth > 0,
            )
          );
        }),
      { timeout: 30_000 },
    )
    .toBe(true);
  // A reload lands on the same page.
  await page.reload();
  await expect(page.getByRole("heading", { level: 3 }).first()).toBeVisible();
});

test("a dialog taller than the space left by the keyboard stays on screen", async ({
  page,
}) => {
  // A phone with the keyboard up: the app's viewport shrinks to this.
  await page.setViewportSize({ width: 390, height: 420 });
  await page.goto("/catalogs");
  await page.getByRole("button", { name: "Add catalog" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  // Polled: the open animation scales it in.
  await expect
    .poll(async () => {
      const box = (await dialog.boundingBox())!;
      return [box.y >= 0, box.y + box.height <= 420];
    })
    .toEqual([true, true]);
  await expect(page.getByRole("button", { name: "Close" })).toBeInViewport();
});

const PRIVATE = "This catalog is on the server's private network";

test.afterEach(({ request }) => allowHost(request, false));

test("saving a catalog on the private network asks once", async ({ page }) => {
  await removeCatalog(page.request);
  await allowHost(page.request, false);
  const loaded = page.waitForResponse(/\/api\/opds-catalogs$/);
  await page.goto("/catalogs");
  await loaded;
  await page.getByRole("button", { name: "Add catalog" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Feed URL").fill(URL);
  await dialog.getByLabel("Name", { exact: true }).fill(NAME);
  await dialog.getByLabel("Username").fill(ADMIN.username);
  await dialog.getByLabel("Password").fill(ADMIN.password);
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(dialog.getByRole("alert")).toContainText(PRIVATE);
  await expect(dialog.getByRole("alert")).toContainText("nginx");
  await dialog.getByRole("button", { name: "Allow and save" }).click();
  await expect(dialog).toHaveCount(0);

  await page.getByText(NAME).click();
  await expect(page.getByText("All books")).toBeVisible();
});

test("a blocked catalog says so, and is on the admin's list until allowed", async ({
  page,
}) => {
  const catalogId = await resetCatalog(page.request);
  await allowHost(page.request, false);
  await page.goto(`/catalogs/${catalogId}`);
  await expect(page.getByText(PRIVATE)).toBeVisible();

  await page.goto("/admin/settings#private-network");
  const card = page.locator("#private-network");
  await expect(card.getByText(`OPDS catalog ${NAME}`)).toBeVisible();
  // What cannot be on the list is said beside the field.
  await card.getByLabel("Host name, IP address or network").fill("0.0.0.0/0");
  await card.getByRole("button", { name: "Allow", exact: true }).click();
  await expect(card.getByText(/Only networks of private/)).toBeVisible();
  await card.getByRole("button", { name: "Allow nginx" }).click();
  await expect(card.getByLabel("Remove nginx")).toBeVisible();
  await card.getByLabel("Remove nginx").click();
  await expect(card.getByLabel("Remove nginx")).toHaveCount(0);

  await page.goto(`/catalogs/${catalogId}`);
  await page.getByRole("button", { name: "Allow nginx" }).click();
  await expect(page.getByText("All books")).toBeVisible();
});
