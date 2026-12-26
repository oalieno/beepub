import crypto from "node:crypto";
import { test, expect, type Page } from "@playwright/test";
import { ADMIN, ADMIN_STATE } from "./helpers";
import {
  openComic,
  pagerState,
  resetProgress,
  setPagerSetting,
  simulateApp,
} from "./ng-helpers";
import { buildPdf, fill, seedPdf } from "./pdf";

/**
 * A PDF in the reader: its pages are drawn by pdf.js in the browser, from
 * parts of the file fetched as they are needed, and shown by the image
 * pager. Every page of the atlas has a colour of its own with a darker bar
 * along its top, so a look at the pixels says which page it is and which
 * way up.
 */

test.use({ storageState: ADMIN_STATE });
test.setTimeout(60_000);

const COLOURS = [
  [230, 90, 90],
  [90, 200, 110],
  [90, 120, 230],
  [230, 200, 70],
  [200, 90, 210],
  [80, 200, 210],
] as const;
const BAR = [40, 40, 40];

const ATLAS = "Harbour Colour Atlas";
const atlas = () =>
  buildPdf(
    ATLAS,
    COLOURS.map((colour, i) => {
      // Page 3 is stored on its side, its top to the left, and turned
      // upright by the page's own rotation; page 4 is wide; page 5 has a
      // printer's margin that is cropped away.
      if (i === 2)
        return {
          size: [595, 420] as [number, number],
          rotate: 90,
          draw: [fill(colour, 0, 0, 595, 420), fill(BAR, 0, 0, 60, 420)].join(
            "\n",
          ),
        };
      const [width, height] = i === 3 ? [842, 595] : [420, 595];
      const margin = i === 4 ? 50 : 0;
      return {
        size: [width + 2 * margin, height + 2 * margin] as [number, number],
        crop:
          i === 4
            ? ([50, 50, 470, 645] as [number, number, number, number])
            : undefined,
        draw: [
          fill([255, 255, 255], 0, 0, 999, 999),
          fill(colour, margin, margin, width, height),
          fill(BAR, margin, margin + height - 60, width, 60),
          // Fine lines in the middle of page 1: grey until enlarged.
          ...(i === 0
            ? Array.from({ length: 200 }, (_, n) =>
                fill([0, 0, 0], 160 + n * 0.5, 250, 0.25, 100),
              )
            : []),
        ].join("\n"),
      };
    }),
    [
      { title: "Red water", page: 0 },
      { title: "Blue water", page: 2 },
      { title: "Violet water", page: 4 },
    ],
  );

/** KOReader's digest of a file (services/partial_md5.py on the server). */
function partialMd5(file: Buffer): string {
  const hash = crypto.createHash("md5");
  for (const at of [0, ...Array.from({ length: 11 }, (_, i) => 1024 * 4 ** i)])
    if (at < file.length) hash.update(file.subarray(at, at + 1024));
  return hash.digest("hex");
}

/** The colours of a page's picture near its top edge and in its lower
 *  half, and the picture's own size. */
function look(page: Page, index: number) {
  return page
    .locator(`[data-testid="image-pager"] [data-page="${index}"] img`)
    .evaluate(async (img: HTMLImageElement) => {
      // (The file behind it: WebKit may not have the element's own pixels
      // ready to be drawn elsewhere, though it shows them.)
      const picture = await createImageBitmap(
        await (await fetch(img.src)).blob(),
      );
      const canvas = new OffscreenCanvas(picture.width, picture.height);
      const context = canvas.getContext("2d")!;
      context.drawImage(picture, 0, 0);
      const at = (x: number, y: number) => [
        ...context
          .getImageData(canvas.width * x, canvas.height * y, 1, 1)
          .data.slice(0, 3),
      ];
      return {
        top: at(0.5, 0.03),
        body: at(0.5, 0.8),
        width: canvas.width,
        height: canvas.height,
      };
    });
}

async function expectPage(page: Page, index: number) {
  const seen = await look(page, index);
  for (const [got, want] of [
    [seen.top, BAR],
    [seen.body, COLOURS[index]],
  ])
    for (let c = 0; c < 3; c++)
      expect(Math.abs(got[c] - want[c]), `page ${index + 1}`).toBeLessThan(8);
  return seen;
}

const goTo = (page: Page, index: number) =>
  page.evaluate((i) => window.__beepubReaderNG.pager.goTo(i), index);
const loaded = (page: Page) =>
  expect
    .poll(() => page.evaluate(() => window.__beepubReaderNG.pager.loaded))
    .toBe(true);

async function openAtlas(page: Page) {
  const bookId = await seedPdf(page.request, ATLAS, atlas);
  await resetProgress(page.request, bookId, "epubcfi(/6/2!/4)");
  await openComic(page, bookId);
  return bookId;
}

test("each page is drawn, upright and cropped, at the size it is shown", async ({
  page,
}) => {
  await openAtlas(page);
  expect((await pagerState(page)).total).toBe(6);
  const box = (await page.getByTestId("image-pager").boundingBox())!;
  const dpr = await page.evaluate(() => devicePixelRatio);
  for (let i = 0; i < 6; i++) {
    await goTo(page, i);
    await loaded(page);
    const seen = await expectPage(page, i);
    const ratio = i === 3 ? 842 / 595 : 420 / 595;
    const height = Math.min(box.height, box.width / ratio) * dpr;
    expect(Math.abs(seen.height - height)).toBeLessThanOrEqual(1);
    expect(Math.abs(seen.width - height * ratio)).toBeLessThanOrEqual(1);
  }
});

test("two pages lie side by side, and a wide one alone", async ({ page }) => {
  await openAtlas(page);
  await setPagerSetting(page, "setting-pager-mode", "Double page");
  await goTo(page, 1);
  await loaded(page);
  expect((await pagerState(page)).shown).toEqual([1, 2]);
  await expectPage(page, 1);
  await expectPage(page, 2);
  // Each is drawn for its half of the screen, and they meet in the middle.
  const boxes = await page
    .locator('[data-testid="image-pager"] [data-page] img')
    .evaluateAll((imgs) => imgs.map((img) => img.getBoundingClientRect()));
  expect(Math.abs(boxes[0].right - boxes[1].left)).toBeLessThan(1);
  await goTo(page, 3);
  await loaded(page);
  expect((await pagerState(page)).shown).toEqual([3]);
  await expectPage(page, 3);
  await setPagerSetting(page, "setting-pager-mode", "Single page");
});

test("scrolled, the pages come as they are reached", async ({ page }) => {
  await openAtlas(page);
  await setPagerSetting(page, "setting-pager-mode", "Continuous vertical");
  const scroller = page.locator('[data-testid="image-pager"] > div');
  await expect(page.locator('[data-page="0"] img')).toBeVisible();
  await expectPage(page, 0);
  await scroller.evaluate((el) => (el.scrollTop = el.scrollHeight));
  await expect.poll(async () => (await pagerState(page)).page).toBe(5);
  await expect(page.locator('[data-page="5"] img')).toBeVisible();
  const { width } = await expectPage(page, 5);
  expect(width).toBe(
    await page.evaluate(
      () =>
        document.querySelector('[data-page="5"]')!.clientWidth *
        devicePixelRatio,
    ),
  );
  await setPagerSetting(page, "setting-pager-mode", "Single page");
});

/** How much the fine lines of page 1 stand out on screen: near nothing
 *  while they run together into grey. */
async function contrast(page: Page) {
  const box = (await page.getByTestId("image-pager").boundingBox())!;
  const shot = await page.screenshot({
    clip: {
      x: box.x + box.width / 2 - 40,
      y: box.y + box.height / 2 - 4,
      width: 80,
      height: 8,
    },
  });
  return page.evaluate(async (data) => {
    const bitmap = await createImageBitmap(
      await (await fetch(`data:image/png;base64,${data}`)).blob(),
    );
    const canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
    const context = canvas.getContext("2d")!;
    context.drawImage(bitmap, 0, 0);
    const row = context.getImageData(0, bitmap.height >> 1, bitmap.width, 1);
    const reds = [...row.data].filter((_, i) => i % 4 === 0);
    return Math.max(...reds) - Math.min(...reds);
  }, shot.toString("base64"));
}

test("enlarged, what is on screen is drawn again, sharp", async ({ page }) => {
  await openAtlas(page);
  const box = (await page.getByTestId("image-pager").boundingBox())!;
  const detail = page.locator('[data-testid="pager-detail"] canvas');
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  // As large as it goes.
  await page.keyboard.down("Control");
  for (let i = 0; i < 20; i++) await page.mouse.wheel(0, -100);
  await page.keyboard.up("Control");
  expect((await pagerState(page)).scale).toBe(5);
  await expect(detail).toHaveCount(1);
  const sharp = await contrast(page);
  // (The picture beneath the layer, by itself.)
  await detail.evaluate((el) => (el.style.visibility = "hidden"));
  expect(sharp).toBeGreaterThan((await contrast(page)) + 60);

  // Moved, the layer goes, and another comes for the new place.
  await detail.evaluate((el) => (el.id = "before-the-move"));
  await page.mouse.wheel(0, 60);
  await expect(page.locator("#before-the-move")).toHaveCount(0);
  await expect(detail).toHaveCount(1);
  await page.mouse.dblclick(box.x + box.width / 2, box.y + box.height / 2);
  await expect(detail).toHaveCount(0);
  expect((await pagerState(page)).scale).toBe(1);
});

test("a window of another size gets pages drawn for it", async ({ page }) => {
  await openAtlas(page);
  const before = await expectPage(page, 0);
  // From here on, any moment without a picture is noted.
  await page.evaluate(() => {
    const host = document.querySelector('[data-testid="image-pager"]')!;
    const seen = { gaps: 0 };
    (window as unknown as { __seen: typeof seen }).__seen = seen;
    new MutationObserver(() => {
      if (!host.querySelector('[data-page="0"] img')) seen.gaps++;
    }).observe(host, { childList: true, subtree: true });
  });
  await page.setViewportSize({ width: 1500, height: 1100 });
  await expect
    .poll(async () => (await look(page, 0)).height)
    .toBeGreaterThan(before.height + 200);
  await expectPage(page, 0);
  expect(
    await page.evaluate(
      () => (window as unknown as { __seen: { gaps: number } }).__seen.gaps,
    ),
  ).toBe(0);
});

test("it opens where it was left, and the contents lead to pages", async ({
  page,
}) => {
  const bookId = await openAtlas(page);
  await page.getByRole("button", { name: "Table of contents" }).click();
  await page.getByText("Violet water", { exact: true }).click();
  await expect.poll(async () => (await pagerState(page)).page).toBe(4);
  await expect(page.getByTestId("ng-chrome")).toContainText(
    "Violet water · 5 / 6",
  );
  await loaded(page);
  await expectPage(page, 4);
  await expect
    .poll(async () => {
      const saved = await page.request.get(`/api/books/${bookId}/progress`);
      return (await saved.json()).section_index;
    })
    .toBe(4);
  await openComic(page, bookId);
  expect((await pagerState(page)).page).toBe(4);
  await expectPage(page, 4);
});

test("an e-reader's page number is offered, and jumped to", async ({
  page,
}) => {
  const bookId = await openAtlas(page);
  await page.goto(`/books/${bookId}`);
  // KOReader sends the page of a PDF as a number, from 1.
  const sent = await page.request.put("/kosync/syncs/progress", {
    headers: {
      "x-auth-user": ADMIN.username,
      "x-auth-key": crypto
        .createHash("md5")
        .update(ADMIN.password)
        .digest("hex"),
    },
    data: {
      document: partialMd5(atlas()),
      progress: "4",
      percentage: 0.6667,
      device: "Kite E-Reader",
      device_id: "e2e-kite-ereader",
    },
  });
  expect(sent.ok()).toBeTruthy();
  await openComic(page, bookId);
  await page.getByRole("dialog").getByRole("button", { name: "Jump" }).click();
  await expect.poll(async () => (await pagerState(page)).page).toBe(3);
  await loaded(page);
  await expectPage(page, 3);
});

test("a login that runs out while reading is renewed", async ({ page }) => {
  const bookId = await seedPdf(page.request, ATLAS, atlas);
  let refused = false;
  await page.route(`**/api/books/${bookId}/content/OEBPS/book.pdf`, (route) => {
    if (refused) return route.continue();
    refused = true;
    return route.fulfill({ status: 401, json: { detail: "expired" } });
  });
  await page.route("**/api/auth/refresh", (route) =>
    route.fulfill({ json: {} }),
  );
  await openComic(page, bookId);
  expect(refused).toBe(true);
});

test("a PDF without text offers nothing that needs it", async ({ page }) => {
  await page.route("**/api/ai/status", (route) =>
    route.fulfill({
      json: { companion: true, tag: true, image: true, embedding: true },
    }),
  );
  await openAtlas(page);
  const chrome = page.getByTestId("ng-chrome");
  await expect(
    chrome.getByRole("button", { name: "Table of contents" }),
  ).toBeVisible();
  for (const name of [/search/i, /highlight/i, /companion/i])
    await expect(chrome.getByRole("button", { name })).toHaveCount(0);
  await page.getByRole("button", { name: "Reader settings" }).click();
  await expect(page.getByTestId("setting-pager-mode")).toBeVisible();
  await expect(page.getByTestId("setting-font-size")).toHaveCount(0);
});

test("of a large file only the parts the pages need are fetched", async ({
  page,
}) => {
  const title = "Harbour Weather Plates";
  const bookId = await seedPdf(page.request, title, () =>
    buildPdf(
      title,
      Array.from({ length: 40 }, (_, i) => ({
        draw: fill(COLOURS[i % 6], 0, 0, 420, 595),
        noise: 400_000,
      })),
    ),
  );
  await resetProgress(page.request, bookId, "epubcfi(/6/2!/4)");
  let fetched = 0;
  let size = 0;
  page.on("response", async (response) => {
    if (!response.url().endsWith("/content/OEBPS/book.pdf")) return;
    expect(response.status()).toBe(206);
    const headers = await response.allHeaders();
    fetched += Number(headers["content-length"]);
    size = Number(headers["content-range"].split("/")[1]);
  });
  await openComic(page, bookId);
  await goTo(page, 29);
  await loaded(page);
  const { body } = await look(page, 29);
  expect(Math.abs(body[0] - COLOURS[5][0])).toBeLessThan(8);
  expect(size).toBeGreaterThan(15_000_000);
  expect(fetched).toBeLessThan(size / 3);
});

test("a PDF that cannot be read says so", async ({ page }) => {
  const bookId = await seedPdf(page.request, ATLAS, atlas);
  await page.route(`**/api/books/${bookId}/content/OEBPS/book.pdf`, (route) =>
    route.fulfill({ status: 200, body: "This was a PDF once." }),
  );
  await page.goto(`/books/${bookId}/read`);
  await expect(
    page.getByText("This PDF cannot be displayed. The file may be damaged."),
  ).toBeVisible();
});

test("a browser that is too old is told so", async ({ page }) => {
  await page.addInitScript(() => {
    delete (URL as { parse?: unknown }).parse;
  });
  const bookId = await seedPdf(page.request, ATLAS, atlas);
  await page.goto(`/books/${bookId}/read`);
  await expect(
    page.getByText(/Reading PDFs needs a newer browser/),
  ).toBeVisible();
});

test("a page whose part of the file does not come can be asked for again", async ({
  page,
}) => {
  const bookId = await seedPdf(page.request, "Harbour Weather Plates", () => {
    throw new Error("made by the test before");
  });
  await resetProgress(page.request, bookId, "epubcfi(/6/2!/4)");
  await openComic(page, bookId);
  await page.route(`**/api/books/${bookId}/content/**`, (route) =>
    route.abort(),
  );
  await goTo(page, 20);
  await expect(page.getByText("This page could not be loaded")).toBeVisible();
  await page.unroute(`**/api/books/${bookId}/content/**`);
  await goTo(page, 21);
  await loaded(page);
  await goTo(page, 20);
  await loaded(page);
  await expect(page.getByText("This page could not be loaded")).toHaveCount(0);
});

test.describe("in the app", () => {
  test.beforeEach(({ page, baseURL }) =>
    simulateApp(page, { serverUrl: baseURL!.replace(/\/$/, "") }),
  );

  /** The file the app's store holds under a path like this. (The plugin's
   *  web version keeps files in a database: a download as it came, what is
   *  written in base64.) */
  const stored = (page: Page, path: string) =>
    page.evaluate(async (path) => {
      const done = <T>(request: IDBRequest<T>) =>
        new Promise<T>((resolve, reject) => {
          request.onsuccess = () => resolve(request.result);
          request.onerror = () => reject(request.error);
        });
      const db = await done(indexedDB.open("Disc"));
      const files: { path: string; content: string | Blob }[] = await done(
        db.transaction("FileStorage").objectStore("FileStorage").getAll(),
      );
      db.close();
      const file = files.find((f) => f.path.includes(path) && f.content)!;
      const base64 =
        typeof file.content === "string"
          ? file.content
          : await new Promise<string>((resolve) => {
              const reader = new FileReader();
              reader.onload = () =>
                resolve((reader.result as string).split(",")[1]);
              reader.readAsDataURL(file.content as Blob);
            });
      return { path: file.path, base64 };
    }, path);

  test("a copy on the device is read without a connection, and shared as the PDF", async ({
    page,
  }) => {
    const bookId = await seedPdf(page.request, ATLAS, atlas);
    await resetProgress(page.request, bookId, "epubcfi(/6/2!/4)");
    // The share sheet stays open until the test has looked at the file.
    await page.addInitScript(() => {
      navigator.share = () =>
        new Promise((resolve) => {
          (window as unknown as { __closeShare: () => void }).__closeShare =
            resolve;
        });
    });
    const share = async () => {
      await page.getByRole("button", { name: "More actions" }).first().click();
      await page.getByText("Download to phone", { exact: true }).click();
      await page.waitForFunction(() => "__closeShare" in window);
      const file = await stored(page, "share/");
      await page.evaluate(() => {
        const w = window as unknown as { __closeShare?: () => void };
        w.__closeShare!();
        delete w.__closeShare;
      });
      expect(file.path).toMatch(/Harbour Colour Atlas\.pdf$/);
      return Buffer.from(file.base64, "base64");
    };

    await page.goto(`/books/${bookId}`);
    expect((await share()).equals(atlas())).toBe(true);

    const asked = page.waitForRequest(`**/api/books/${bookId}/offline`);
    await page
      .getByRole("button", { name: "Download to this device" })
      .first()
      .click();
    await asked;
    // (Found again on the server by the digest of the PDF.)
    await expect(
      page.getByRole("button", { name: /Downloaded to this device/ }).first(),
    ).toBeVisible({ timeout: 30_000 });
    const entries = await page.evaluate(() =>
      JSON.parse(localStorage.getItem("CapacitorStorage.local-library")!),
    );
    expect(entries).toHaveLength(1);
    expect(entries[0]).toMatchObject({
      title: ATLAS,
      format: "pdf",
      digest: partialMd5(atlas()),
    });
    await page.route("**/api/books/*/file", (route) => route.abort());
    expect((await share()).equals(atlas())).toBe(true);

    await page.route("**/api/**", (route) => route.abort());
    await openComic(page, bookId);
    await goTo(page, 2);
    await loaded(page);
    await expectPage(page, 2);
    await goTo(page, 5);
    await loaded(page);
    await expectPage(page, 5);
  });
});
