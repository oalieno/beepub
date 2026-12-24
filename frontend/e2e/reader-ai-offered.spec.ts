import { test, expect, type Page } from "@playwright/test";
import { ADMIN_STATE } from "./helpers";
import {
  iphone,
  openBook,
  pointOnWord,
  seedBook,
  touchTap,
} from "./ng-helpers";

/**
 * The reader offers an AI feature where the server has it set up, and says
 * nothing of it where it has not: a button that can only answer "not set
 * up" is no use to a reader. Each feature has a model of its own, so each
 * is asked for by itself. (The stack has none; the test gives the answer.)
 */

test.use({ storageState: ADMIN_STATE });
test.setTimeout(60_000);

const NONE = { companion: false, tag: false, image: false, embedding: false };

async function openWith(page: Page, status: Partial<typeof NONE>) {
  await page.route("**/api/ai/status", (route) =>
    route.fulfill({ json: { ...NONE, ...status } }),
  );
  const answered = page.waitForResponse("**/api/ai/status");
  await openBook(page, await seedBook(page.request));
  await answered;
}

/** Select a word, by a long press or with the mouse: the menu that comes
 *  up over it. */
async function selectionMenu(page: Page, touch: boolean) {
  const { x, y } = (await pointOnWord(page, "librarian", 0))!;
  if (touch) {
    const cdp = await page.context().newCDPSession(page);
    await touchTap(cdp, { x, y }, 900);
  } else {
    await page.mouse.move(x - 20, y);
    await page.mouse.down();
    await page.mouse.move(x + 20, y, { steps: 5 });
    await page.mouse.up();
  }
  const menu = page.getByTestId("highlight-menu");
  await expect(menu).toBeVisible();
  return menu;
}

for (const [name, device] of [
  ["phone", iphone],
  ["desktop", {}],
] as const) {
  test.describe(name, () => {
    test.use(device);
    const phone = name === "phone";

    const showBar = async (page: Page) => {
      if (phone) {
        const { width, height } = page.viewportSize()!;
        await page.touchscreen.tap(width / 2, height / 2);
      }
      const toc = page
        .getByRole("button", { name: "Table of Contents" })
        .locator("visible=true");
      await expect(toc).toBeVisible();
      return toc;
    };
    const companion = (page: Page) =>
      page
        .getByRole("button", { name: "AI Companion" })
        .locator("visible=true");

    test("without AI on the server, none of it is offered", async ({
      page,
    }) => {
      await openWith(page, {});
      const menu = await selectionMenu(page, phone);
      await expect(menu.getByTitle("Copy")).toBeVisible();
      await expect(menu.getByTitle("Ask Companion")).toHaveCount(0);
      await expect(menu.getByTitle("AI Illustration")).toHaveCount(0);

      await openWith(page, {});
      const toc = await showBar(page);
      await expect(companion(page)).toHaveCount(0);
      await toc.click();
      await expect(page.getByRole("button", { name: "Recap" })).toHaveCount(0);
    });

    test("what the server has is offered, each by itself", async ({ page }) => {
      await openWith(page, { companion: true });
      let menu = await selectionMenu(page, phone);
      await expect(menu.getByTitle("Ask Companion")).toBeVisible();
      await expect(menu.getByTitle("AI Illustration")).toHaveCount(0);

      await openWith(page, { image: true });
      menu = await selectionMenu(page, phone);
      await expect(menu.getByTitle("AI Illustration")).toBeVisible();
      await expect(menu.getByTitle("Ask Companion")).toHaveCount(0);

      await openWith(page, { companion: true, tag: true });
      const toc = await showBar(page);
      await expect(companion(page)).toBeVisible();
      await toc.click();
      await expect(page.getByRole("button", { name: "Recap" })).toBeVisible();
    });
  });
}
