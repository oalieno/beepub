import { expect, test, type Page } from "@playwright/test";
import { ADMIN_STATE, LIBRARY_NAME, unrouteAfterEach } from "./helpers";

/**
 * A book's tags are one list: automatic until edited, the owner's from
 * then on (none at all, if they want none), automatic again when they say
 * so. The automatic ones come from a
 * store, which e2e does not ask, so the answer is given them here until
 * the book has tags of its own.
 */

test.use({ storageState: ADMIN_STATE });
unrouteAfterEach();

const TITLE = "E2E 標籤歸誰";

async function book(page: Page): Promise<string> {
  const request = page.request;
  const libraries = await (await request.get("/api/libraries")).json();
  const library = libraries.find(
    (l: { name: string }) => l.name === LIBRARY_NAME,
  );
  const made = await request.post("/api/books/physical", {
    data: { library_id: library.id, title: TITLE },
  });
  expect(made.ok()).toBe(true);
  return (await made.json()).id;
}

const automatic = [
  ["science fiction", "科幻"],
  ["horror", "恐怖"],
].map(([tag, label], i) => ({
  id: `00000000-0000-4000-8000-00000000000${i}`,
  tag,
  label,
  label_hans: label,
  category: "genre",
  source: "external",
  confidence: 1,
}));

test("a wrong tag is taken off in the edit page, and stays off", async ({
  page,
}) => {
  const id = await book(page);
  try {
    await page.route(`**/api/books/${id}`, async (route) => {
      if (route.request().method() !== "GET") return route.continue();
      const response = await route.fetch();
      const body = await response.json();
      if (!body.tags) body.book_tags = automatic;
      await route.fulfill({ response, json: body });
    });

    await page.route(`**/api/books/${id}/tags/automatic`, (route) =>
      route.fulfill({ json: automatic }),
    );

    await page.goto(`/books/${id}`);
    await expect(page.getByRole("button", { name: "Horror" })).toBeVisible();

    // The field opens on the tags the page shows.
    await page.goto(`/books/${id}/edit`);
    const field = page.getByLabel("Tags");
    await expect(field).toHaveValue("Science Fiction, Horror");

    // Saved untouched, the book stays on its automatic tags.
    await page.getByLabel("Publisher").fill("海風社");
    await page.getByRole("button", { name: "Save" }).click();
    await page.waitForURL(`**/books/${id}`);
    let saved = await (await page.request.get(`/api/books/${id}`)).json();
    expect(saved.publisher).toBe("海風社");
    expect(saved.tags).toBeNull();

    await page.goto(`/books/${id}/edit`);
    await field.fill("Science Fiction, 讀書會選書");
    await page.getByRole("button", { name: "Save" }).click();
    await page.waitForURL(`**/books/${id}`);
    await expect(
      page.getByRole("button", { name: "讀書會選書" }),
    ).toBeVisible();
    await expect(
      page.getByRole("button", { name: "Science Fiction" }),
    ).toBeVisible();
    await expect(page.getByRole("button", { name: "Horror" })).toHaveCount(0);
    saved = await (await page.request.get(`/api/books/${id}`)).json();
    expect(saved.tags).toEqual(["Science Fiction", "讀書會選書"]);
    expect(saved.book_tags.map((t: { tag: string }) => t.tag)).toEqual([
      "science fiction",
    ]);

    // A tag of the owner's own leads to the books that carry it.
    await page.getByRole("button", { name: "讀書會選書" }).click();
    await page.waitForURL(/\/libraries\/.*tag=/);
    await expect(page.getByText(TITLE).first()).toBeVisible();

    // All of them off: a book may have no tags.
    await page.goto(`/books/${id}/edit`);
    await field.fill("");
    await page.getByRole("button", { name: "Save" }).click();
    await page.waitForURL(`**/books/${id}`);
    await expect(page.getByRole("heading", { name: TITLE })).toBeVisible();
    await expect(page.getByRole("button", { name: "Horror" })).toHaveCount(0);
    saved = await (await page.request.get(`/api/books/${id}`)).json();
    expect(saved.tags).toEqual([]);

    // Given back among the versions, the automatic ones return.
    await page.goto(`/books/${id}/edit`);
    await expect(field).toHaveValue("");
    await field
      .locator("xpath=ancestor::div[1]")
      .getByTitle("Versions")
      .click();
    await page.locator("[data-version-card]", { hasText: "Automatic" }).click();
    await expect(field).toHaveValue("Science Fiction, Horror");
    await page.getByRole("button", { name: "Save" }).click();
    await page.waitForURL(`**/books/${id}`);
    await expect(page.getByRole("button", { name: "Horror" })).toBeVisible();
    saved = await (await page.request.get(`/api/books/${id}`)).json();
    expect(saved.tags).toBeNull();
  } finally {
    await page.request.delete(`/api/books/${id}`);
  }
});
