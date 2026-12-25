import { test, expect } from "@playwright/test";
import { ADMIN_STATE, unrouteAfterEach } from "./helpers";
import {
  NINE_CHAPTERS_BOOK,
  PLATES_BOOK,
  openBook,
  resetProgress,
  seedFixture,
} from "./ng-helpers";

/**
 * A book's scripts do not run. A chapter is shown in a frame of the
 * app's own origin, so a script in it would act as the reader — call
 * the API with their session, read what the page holds. Whatever form
 * it takes in the book (a script element, a handler attribute, a
 * `javascript:` link), it stays text.
 */

test.use({ storageState: ADMIN_STATE });
test.setTimeout(120_000);
unrouteAfterEach();

declare global {
  interface Window {
    __ranInline?: number;
    __ranHandler?: number;
    __ranLink?: number;
  }
}

test("a script in a book — an element, a handler, a javascript: link — does not run", async ({
  page,
  request,
}) => {
  const bookId = await seedFixture(request, NINE_CHAPTERS_BOOK);
  await resetProgress(request, bookId);
  await page.route("**/api/books/*/content/**", async (route) => {
    if (!/\.xhtml$/.test(new URL(route.request().url()).pathname))
      return route.continue();
    const response = await route.fetch();
    const body = (await response.text())
      .replace("</head>", "<script>window.top.__ranInline = 1;</script></head>")
      .replace(
        "</body>",
        '<script>window.top.__ranInline = 2;</script><img id="trap" src="no-such-image" onerror="window.top.__ranHandler = 1" alt=""/><a id="link" href="javascript:void(window.top.__ranLink = 1)">x</a></body>',
      );
    await route.fulfill({ response, body });
  });
  await openBook(page, bookId, { turn: "fade" }, NINE_CHAPTERS_BOOK);

  const state = await page.evaluate(async () => {
    const doc: Document = window.__beepubReaderNG.core.getContents()[0].doc;
    (doc.getElementById("link") as HTMLElement | null)?.click();
    await new Promise((r) => setTimeout(r, 500));
    return {
      // The book's own markup is all still there: positions in it
      // (highlights, progress) count its elements.
      scripts: doc.querySelectorAll("script").length,
      trap: !!doc.getElementById("trap"),
      policy:
        doc
          .querySelector('meta[http-equiv="Content-Security-Policy"]')
          ?.getAttribute("content") ?? null,
      ran: [window.__ranInline, window.__ranHandler, window.__ranLink],
    };
  });
  expect(state.scripts).toBe(2);
  expect(state.trap).toBe(true);
  expect(state.policy).toContain("script-src 'none'");
  expect(state.ran).toEqual([undefined, undefined, undefined]);
});

/**
 * Nothing in a book is fetched from the internet: what a chapter names on
 * another site (a picture, a stylesheet, a font, a page to go on to) would
 * tell that site who is reading, and when. The book's own files, and what
 * the app sets a page in, come as ever.
 */
const OUTSIDE = "https://outside.example";

for (const turn of ["fade", "scroll"] as const)
  test(`a book loads nothing from another site (${turn})`, async ({
    page,
    request,
  }) => {
    const bookId = await seedFixture(request, PLATES_BOOK);
    await resetProgress(request, bookId);
    const asked: string[] = [];
    await page.route(`${OUTSIDE}/**`, (route) => {
      asked.push(new URL(route.request().url()).pathname);
      return route.fulfill({ status: 200, body: "" });
    });
    await page.route("**/api/books/*/content/**", async (route) => {
      if (!/\.xhtml$/.test(new URL(route.request().url()).pathname))
        return route.continue();
      const response = await route.fetch();
      const body = (await response.text())
        .replace(
          /<html/,
          `<?xml-stylesheet type="text/css" href="${OUTSIDE}/pi.css"?><html`,
        )
        .replace(
          "</head>",
          `<meta http-equiv="refresh" content="1;url=${OUTSIDE}/refresh"/>
           <link rel="stylesheet" href="${OUTSIDE}/link.css"/>
           <style>@import url("${OUTSIDE}/import.css");
             @font-face { font-family: Far; src: url("${OUTSIDE}/font.woff2"); }
             .far { font-family: Far; background: url("${OUTSIDE}/sheet.png"); }</style></head>`,
        )
        .replace(
          "</body>",
          `<div id="outside"><p class="far" style="border-image: url(${OUTSIDE}/inline.png) 1">far</p>
           <img src="${OUTSIDE}/img.png" srcset="${OUTSIDE}/srcset.png 2x" alt=""/>
           <svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="9" height="9"><image xlink:href="${OUTSIDE}/svg.png" width="9" height="9"/></svg>
           <video src="${OUTSIDE}/video.mp4" poster="${OUTSIDE}/poster.png"></video><audio src="${OUTSIDE}/audio.mp3" preload="auto"></audio>
           <iframe src="${OUTSIDE}/frame"></iframe></div></body>`,
        );
      await route.fulfill({ response, body });
    });
    await openBook(page, bookId, { turn }, PLATES_BOOK);

    const state = await page.evaluate(async () => {
      // Longer than the refresh in the chapter waits.
      await new Promise((r) => setTimeout(r, 2500));
      const doc: Document = window.__beepubReaderNG.core.getContents()[0].doc;
      const own = Array.from(doc.images).filter((i) => !i.closest("#outside"));
      await Promise.all(own.map((i) => i.decode().catch(() => {})));
      return {
        there: !!doc.getElementById("outside"),
        pictures: own.map((i) => i.naturalWidth > 0),
        // The app's own punctuation font, from the app's own address.
        punctuation: await doc.fonts
          .load('16px "BeePub VPunct Serif"', "「")
          .then((faces) => faces.length),
      };
    });
    expect(asked).toEqual([]);
    expect(state.there).toBe(true);
    expect(state.pictures.every(Boolean)).toBe(true);
    expect(state.punctuation).toBe(1);
  });

test("a book's description loads no picture from another site", async ({
  page,
  request,
}) => {
  const bookId = await seedFixture(request, NINE_CHAPTERS_BOOK);
  const write = (description: string | null) =>
    request.put(`/api/books/${bookId}/metadata`, { data: { description } });
  const asked: string[] = [];
  await page.route(`${OUTSIDE}/**`, (route) => {
    asked.push(route.request().url());
    return route.fulfill({ status: 200, body: "" });
  });
  expect(
    (
      await write(
        `<p>Told in nine parts.<img src="${OUTSIDE}/blurb.png" alt="far"></p>`,
      )
    ).ok(),
  ).toBe(true);
  try {
    await page.goto(`/books/${bookId}`);
    await expect(page.getByText("Told in nine parts.").first()).toBeVisible();
    await page.waitForLoadState("networkidle");
    expect(asked).toEqual([]);
  } finally {
    await write(null);
  }
});
