import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  expect,
  devices,
  test,
  type APIRequestContext,
  type CDPSession,
  type Page,
} from "@playwright/test";
import { LIBRARY_NAME } from "./helpers";

/**
 * Shared plumbing for the reader-ng specs: fixture seeding, opening
 * the reader at a known geometry, engine readouts through the debug handle
 * (the section iframe lives in a closed shadow root), and trusted touch
 * input over CDP (which includes the browser's own click synthesis).
 */

export const FIXTURES = path.join(
  path.dirname(fileURLToPath(import.meta.url)),
  "fixtures",
);

/** iPhone 13 descriptor minus the browser it names: the reader's iOS
 *  paths are UA-gated, and the suite runs on chromium. */
export const { defaultBrowserType: _webkit, ...iphone } = devices["iPhone 13"];

declare global {
  interface Window {
    __beepubReaderNG?: any;
    __menuLog?: string[];
    __menuT0?: number;
    __menuFrames?: { left: string; l: number; r: number }[];
    __fades?: number[];
    __turns?: string[];
    __lift?: { ghostIndex: number | null } | null;
    __restoreLoad?: () => void;
    __releaseLoad?: () => void;
    __armLift?: () => void;
    __liveLoads?: number;
    __stuckGhost?: unknown;
  }
}

export interface Fixture {
  file: string;
  /** Substring of the display title the library search matches on. */
  title: string;
  /** Text the first rendered section must contain before a test starts. */
  readyText: string;
  /** Upload content type; EPUB unless the fixture says otherwise. */
  mimeType?: string;
}

export const TOUCH_BOOK: Fixture = {
  file: "e2e-touch-book.epub",
  title: "Flicker Repro Book",
  readyText: "starship librarian",
};

/** Two chapters of unique sentences (the heal tests need unambiguous
 *  quotes). */
export const ANCHOR_BOOK: Fixture = {
  file: "e2e-anchor-book.epub",
  title: "Anchor Drift Ledger",
  readyText: "lighthouse keeper",
};

export const VERTICAL_BOOK: Fixture = {
  file: "e2e-vertical-book.epub",
  title: "縱書測試之卷",
  readyText: "話說天下大勢",
};

export const VPUNCT_BOOK: Fixture = {
  file: "e2e-vpunct-book.epub",
  title: "E2E 直排標點測試",
  readyText: "免費服務已終止",
};

/** One long vertical-rl chapter: many pages to page through. */
export const VERTICAL_LONG_BOOK: Fixture = {
  file: "e2e-vertical-long-book.epub",
  title: "直書均勻格線",
  readyText: "話說天下大勢分久必合",
};

/** Two chapters with a ~15:1 text-size ratio: the weight scale has a
 *  shape uniform section counting could not fake. */
export const CHAPTERS_BOOK: Fixture = {
  file: "e2e-vertical-chapters-book.epub",
  title: "直書跨章格線",
  readyText: "甲章首段",
};

/** Three vertical chapters, one per section, each TOC entry pointing at
 *  an empty <p id> that sits behind another empty <p> and ahead of the
 *  heading — the way a publisher's export anchors its chapters. */
export const CHAPTER_ANCHORS_BOOK: Fixture = {
  file: "e2e-chapter-anchors-book.epub",
  title: "守塔人的三則日誌",
  readyText: "潮汐之章第1段",
};

/** One vertical chapter with a tall illustration alone in its own
 *  paragraph between blank lines, mid-text — a light novel's plate. */
export const VERTICAL_PLATE_BOOK: Fixture = {
  file: "e2e-vertical-plate-book.epub",
  title: "風車郵差的插圖頁",
  readyText: "風車之章第1段",
};

/** A vertical-rl book (page progression rtl) with a horizontal-tb
 *  illustration plate between its two chapters — the shape that made
 *  page turns loop at every chapter start. */
export const VERTICAL_MIXED_BOOK: Fixture = {
  file: "e2e-vertical-mixed-book.epub",
  title: "直書夾橫幅插畫卷",
  readyText: "卷一其1",
};

/** The same book with no page-progression-direction declared: the
 *  direction has to be inferred from its vertical text. */
export const VERTICAL_MIXED_UNDECLARED_BOOK: Fixture = {
  file: "e2e-vertical-mixed-undeclared-book.epub",
  title: "未宣告直書插畫卷",
  readyText: "卷一其1",
};

/** A vertical book (page progression rtl) that opens on two horizontal
 *  colour plates linking a sheet with no writing mode; its chapters and
 *  colophon link the vertical sheet. The second chapter is the longest. */
export const VERTICAL_PLATES_FIRST_BOOK: Fixture = {
  file: "e2e-vertical-plates-first-book.epub",
  title: "直書卷首彩頁試驗帖",
  readyText: "首章其1",
};

/** A horizontal zh-TW novel, no page-progression-direction, whose
 *  manifest holds a vertical-rl sheet that only its colophon links. */
export const HORIZONTAL_VERTICAL_COLOPHON_BOOK: Fixture = {
  file: "e2e-horizontal-vertical-colophon-book.epub",
  title: "港燈橫排夜記",
  readyText: "港燈首章第1段",
};

/** A horizontal zh-TW novel, no page-progression-direction, whose
 *  publisher boilerplate sheet carries `body.vrtl { writing-mode:
 *  vertical-rl }` on a class the body never wears (a Taiwanese
 *  publisher's InDesign export). Reads left to right. */
export const RAINY_POST_OFFICE_BOOK: Fixture = {
  file: "e2e-rainy-post-office-book.epub",
  title: "雨季郵局",
  readyText: "雨季郵局首頁",
};

/** Built like the Japanese publishers' ebpaj template: the one linked
 *  stylesheet is a shell of @import rules, and the writing mode, fonts
 *  and classes live in the imported sheets (one of which imports again).
 *  Nothing renders right unless the whole @import chain is resolved. */
export const IMPORT_SHELL_BOOK: Fixture = {
  file: "e2e-import-shell-book.epub",
  title: "縱組範本試驗帖",
  readyText: "縱組範本首行",
};

/** A book made on a case-insensitive file system: its OPF lists
 *  `style/main.css` and `text/chapter1.xhtml`, the zip holds `Style/` and
 *  `Text/`, the chapter links `../Style/main.css`, and two images the OPF
 *  lists (the cover among them) are not in the zip at all. Calibre opens
 *  such books; so must the upload, the server and the reader. */
export const CASE_FOLDED_BOOK: Fixture = {
  file: "e2e-case-folded-book.epub",
  title: "運河郵差大小寫試驗帖",
  readyText: "運河郵差首行",
};

/** Three long horizontal chapters (some sixty phone pages each) of
 *  numbered log entries: laying one out is real work, the way a novel's
 *  chapter is on a phone. */
export const LONG_CHAPTERS_BOOK: Fixture = {
  file: "e2e-long-chapters-book.epub",
  title: "Signal Station Daybooks",
  readyText: "Signal log northgate entry 0001",
};

/** Nine vertical chapters, one per section and TOC entry (the last a
 *  short 版權頁), some seventeen phone pages each; the fifth carries a
 *  small inline picture. Enough sections that opening the book does not
 *  fetch them all: the reader's prefetch reaches three ahead. */
export const NINE_CHAPTERS_BOOK: Fixture = {
  file: "e2e-nine-chapters-book.epub",
  title: "渡船九日誌",
  readyText: "啟航之章第1段",
};

/** Nested TOC with fragment entries, a same-file footnote, a cross-file
 *  note reference, a plain cross-file link, one unique search token
 *  ("quillstorm") and one frequent one ("lantern"). */
export const NOTES_BOOK: Fixture = {
  file: "e2e-notes-book.epub",
  title: "Margin Notes Almanac",
  readyText: "almanac opens with lanterns",
};

/** Four short chapters; chapters 2–4 each open on a plate (an <img>, an
 *  SVG <image>, an <img>) under OEBPS/images, referenced with `../` from
 *  OEBPS/text — the shape the image prefetch has to resolve. */
export const PLATES_BOOK: Fixture = {
  file: "e2e-plates-book.epub",
  title: "Copperplate Weather Journal",
  readyText: "frost ledger kept by a lighthouse cook",
};

/** A horizontal zh-TW novel, no page-progression-direction: four chapters
 *  of text (sections 0, 2, 4, 6) with a plate that fills the page between
 *  each two — an <img> in a box (1), an SVG <image> (3), an <img> in a
 *  paragraph (5). */
export const FULL_PAGE_PLATES_BOOK: Fixture = {
  file: "e2e-full-page-plates-book.epub",
  title: "霧燈島測繪員手札",
  readyText: "霧冊甲章第001段",
};

/** A plain-text novel the way they come off the net: 《title》 and 作者
 *  header lines, a TOC listing up top, two parts (卷) of chapters (章)
 *  and a 番外, paragraphs indented with full-width spaces. Uploaded as
 *  TXT; the server converts it to an EPUB. */
/** Simplified Chinese; the converted title is what the seeded book carries. */
export const SIMPLIFIED_TXT_BOOK: Fixture = {
  file: "e2e-fog-harbour.txt",
  title: "霧港夜航",
  readyText: "沒有燈的船",
  mimeType: "text/plain",
};

/** Simplified Chinese, uploaded unconverted for the detail-page action. */
export const SIMPLIFIED_TXT_BOOK_2: Fixture = {
  file: "e2e-lighthouse-keeper.txt",
  title: "灯塔守夜人",
  readyText: "守夜人",
  mimeType: "text/plain",
};

/** Calibre-made AZW3 (KF8): unpacks to an EPUB whose first spine item
 *  is a non-linear cover page; chapter two carries an inline image. */
export const AZW3_BOOK: Fixture = {
  file: "e2e-windmill-postman.azw3",
  title: "風車島郵差",
  readyText: "風車島上只有一個郵差",
  mimeType: "application/vnd.amazon.ebook",
};

/** Old MOBI7: one HTML file, split on its page breaks at ingest. */
export const MOBI7_BOOK: Fixture = {
  file: "e2e-ferry-last-boat.mobi",
  title: "渡口的最後一班船",
  readyText: "船夫從不等人",
  mimeType: "application/x-mobipocket-ebook",
};

export const TXT_BOOK: Fixture = {
  file: "e2e-tide-clocktower.txt",
  title: "潮汐鐘樓手記",
  readyText: "退潮之後",
  mimeType: "text/plain",
};

/** Upload the fixture into the E2E library once; return its book id.
 *  Seeding by title keeps re-runs from piling copies into the persistent
 *  e2e database (which skews the search ranking other specs rely on). */
export async function seedFixture(
  request: APIRequestContext,
  fixture: Fixture,
): Promise<string> {
  const libraries = await (await request.get("/api/libraries")).json();
  const library = libraries.find(
    (l: { name: string }) => l.name === LIBRARY_NAME,
  );
  expect(library).toBeTruthy();
  // Search by title rather than scan a page: the library outgrows any
  // page size. Oldest first — the digest lookup that links a downloaded
  // copy picks the earliest book with that file, so seed that one.
  const params = new URLSearchParams({
    library: library.id,
    search: fixture.title,
    sort: "created_at",
    order: "asc",
    limit: "200",
  });
  const books = await (await request.get(`/api/books?${params}`)).json();
  const existing = books.items?.find((b: Record<string, string>) =>
    (b.display_title ?? b.epub_title ?? "").includes(fixture.title),
  );
  if (existing) return existing.id;
  const uploaded = await request.post("/api/books", {
    multipart: {
      file: {
        name: fixture.file,
        mimeType: fixture.mimeType ?? "application/epub+zip",
        buffer: fs.readFileSync(path.join(FIXTURES, fixture.file)),
      },
      library_id: library.id,
    },
  });
  expect(uploaded.ok()).toBeTruthy();
  return (await uploaded.json()).id;
}

/**
 * The reader reads a CJK book's heaviest section at open, to settle its
 * writing mode, and keeps it in memory. NINE_CHAPTERS_BOOK's chapters
 * weigh the same but for one character (the fifth's, past the prefetch's
 * reach): for the specs about what is in memory, its record caps them at
 * the first chapter's size, so the heaviest is one the reader has anyway
 * and every chapter past the reach stays out.
 */
export async function capWeightsAtFirst(page: Page, bookId: string) {
  await page.route(`**/api/books/${bookId}`, async (route) => {
    const response = await route.fetch();
    const book = await response.json();
    const weights: number[] | null = book.section_weights;
    if (weights?.length)
      book.section_weights = weights.map((w) => Math.min(w, weights[0]));
    await route.fulfill({ response, json: book });
  });
}

export function seedBook(request: APIRequestContext) {
  return seedFixture(request, TOUCH_BOOK);
}

/** What the browser says of its connection (`navigator.connection`),
 *  from the first script on. `{ saveData: true }` is how a spec keeps the
 *  reader from bringing in the rest of a streamed book's text behind the
 *  page: the specs about chapters that are not in memory need them to
 *  stay out. */
export function connection(
  page: Page,
  value: { saveData?: boolean; type?: string },
) {
  return page.addInitScript((value) => {
    Object.defineProperty(Navigator.prototype, "connection", {
      configurable: true,
      get: () => value,
    });
  }, value);
}

/** Activate an element of the rendered section by selector (a synthetic
 *  click bubbles to the document like a real one). */
export function clickInSection(page: Page, selector: string) {
  return page.evaluate((sel) => {
    const doc: Document = window.__beepubReaderNG.core.getContents()[0].doc;
    const el = doc.querySelector(sel) as HTMLElement | null;
    if (!el) throw new Error(`no element ${sel} in the section`);
    el.click();
  }, selector);
}

/** Put a book's saved position back on its first page (progress rows
 *  persist across runs; the reader restores them). */
export async function resetProgress(
  request: APIRequestContext,
  bookId: string,
  cfi = "epubcfi(/6/2!/4/2/1:0)",
) {
  const res = await request.put(`/api/books/${bookId}/progress`, {
    data: { cfi, percentage: 0, section_index: 0, section_page: 1 },
  });
  expect(res.ok()).toBeTruthy();
}

/** The one-time gesture coach mark (shared key with the current reader)
 *  would sit over the page and eat the first tap of every fresh context. */
export function seedGesturesSeen(page: Page) {
  return page.addInitScript(() => {
    try {
      localStorage.setItem("reader-gestures-seen", "1");
    } catch {
      // storage unavailable — the hint shows, which only matters on device
    }
  });
}

/** Open the reader at a fixed geometry and wait for the first section.
 *  `overrides` are query params, plus `restore: "1"` to keep the reader's
 *  own restored position instead of resetting to the first page.
 *
 *  Page turns are bare jumps (`turn=instant`, a mode only the query
 *  reaches) so a spec can read the page right after turning it; pass
 *  `turn: "fade"` / `"slide"` for the reader's own modes, or `turn: ""`
 *  to leave the choice to what is stored. */
export async function openBook(
  page: Page,
  bookId: string,
  overrides: Record<string, string> = {},
  fixture: Fixture = TOUCH_BOOK,
) {
  const { restore, ...query } = overrides;
  // Session-only overrides of the reader settings (px gutters: mx is
  // left/right, my top/bottom).
  const params = new URLSearchParams({
    size: "18",
    lh: "1.8",
    mx: "24",
    my: "48",
    turn: "instant",
    // The device's own serif: the typefaces the app serves arrive in
    // slices, and a page set before they have is set again after.
    font: "serif",
    ...query,
  });
  if (!params.get("turn")) params.delete("turn");
  if (!params.get("font")) params.delete("font");
  await seedGesturesSeen(page);
  await page.goto(`/books/${bookId}/read?${params}`);
  await page.waitForFunction(
    () => !!window.__beepubReaderNG?.core?.lastLocation,
    null,
    { timeout: 30_000 },
  );
  // The reader restores saved progress (possibly another section, left by
  // an earlier test); the specs assume the first section's first page
  // unless they asked for a target themselves.
  if (!query.cfi && !restore) {
    // First linear section: a converted Kindle book opens on a
    // non-linear cover page at index 0.
    const first = await page.evaluate(() => {
      const core = window.__beepubReaderNG.core;
      const index = core.firstLinearIndex();
      core.goTo(index);
      return index;
    });
    await expect
      .poll(() =>
        page.evaluate((index) => {
          const l = window.__beepubReaderNG.core.lastLocation;
          return l.index === index && l.fraction === 0;
        }, first),
      )
      .toBe(true);
  }
  await expect
    .poll(() =>
      page.evaluate((text) => {
        const doc: Document = window.__beepubReaderNG.core.getContents()[0].doc;
        return doc.body?.textContent?.includes(text) ?? false;
      }, fixture.readyText),
    )
    .toBe(true);
  await page.waitForTimeout(500);
}

export function location(page: Page) {
  return page.evaluate(() => {
    const l = window.__beepubReaderNG.core.lastLocation;
    return {
      index: l.index as number,
      fraction: l.fraction as number,
      reason: l.reason as string,
    };
  });
}

/** Record every show/hide of the highlight menu with a timestamp. */
export async function armMenuWatcher(page: Page) {
  await page.evaluate(() => {
    window.__menuLog = [];
    window.__menuT0 = performance.now();
    let visible = !!document.querySelector('[data-testid="highlight-menu"]');
    new MutationObserver(() => {
      const v = !!document.querySelector('[data-testid="highlight-menu"]');
      if (v === visible) return;
      visible = v;
      window.__menuLog!.push(
        `${Math.round(performance.now() - window.__menuT0!)}ms ${v ? "SHOW" : "HIDE"}`,
      );
    }).observe(document.body, { childList: true, subtree: true });
  });
}

export function menuTimeline(page: Page): Promise<string[]> {
  return page.evaluate(() => window.__menuLog ?? []);
}

/** Leaves a test out of a run in another browser, and says why. */
export function onlyInChromium(why: string) {
  test.skip(test.info().project.name !== "chromium", why);
}

export const TOUCHES = "touches are put in over Chromium's DevTools protocol";

export async function touchTap(
  cdp: CDPSession,
  pt: { x: number; y: number },
  holdMs: number,
) {
  await cdp.send("Input.dispatchTouchEvent", {
    type: "touchStart",
    touchPoints: [{ x: pt.x, y: pt.y }],
  });
  await new Promise((resolve) => setTimeout(resolve, holdMs));
  await cdp.send("Input.dispatchTouchEvent", {
    type: "touchEnd",
    touchPoints: [],
  });
}

export async function swipe(
  cdp: CDPSession,
  from: { x: number; y: number },
  to: { x: number; y: number },
) {
  await cdp.send("Input.dispatchTouchEvent", {
    type: "touchStart",
    touchPoints: [{ x: from.x, y: from.y }],
  });
  for (const f of [0.25, 0.5, 0.75, 1]) {
    await new Promise((resolve) => setTimeout(resolve, 30));
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchMove",
      touchPoints: [
        { x: from.x + (to.x - from.x) * f, y: from.y + (to.y - from.y) * f },
      ],
    });
  }
  await cdp.send("Input.dispatchTouchEvent", {
    type: "touchEnd",
    touchPoints: [],
  });
}

/** Viewport point of a word inside the section iframe (nth occurrence).
 *  The iframe lives in a closed shadow root: reach it through the engine. */
export async function pointOnWord(
  page: Page,
  word: string,
  occurrence: number,
) {
  return page.evaluate(
    ([word, occurrence]) => {
      const doc: Document = window.__beepubReaderNG.core.getContents()[0].doc;
      const io = (
        doc.defaultView!.frameElement as HTMLIFrameElement
      ).getBoundingClientRect();
      const walker = doc.createTreeWalker(doc.body, NodeFilter.SHOW_TEXT);
      let hits = 0;
      while (walker.nextNode()) {
        const node = walker.currentNode;
        const idx = (node.textContent ?? "").indexOf(word as string);
        if (idx < 0 || hits++ < (occurrence as number)) continue;
        const range = doc.createRange();
        range.setStart(node, idx + 1);
        range.setEnd(node, idx + (word as string).length - 1);
        const rect = range.getBoundingClientRect();
        return {
          x: io.left + rect.left + rect.width / 2,
          y: io.top + rect.top + rect.height / 2,
        };
      }
      return null;
    },
    [word, occurrence] as const,
  );
}

/** The iOS selection overlay's group opacity and tile fill. */
export function overlayState(page: Page) {
  return page.evaluate(() => {
    const doc: Document = window.__beepubReaderNG.core.getContents()[0].doc;
    const el = doc.getElementById("beepub-sel-overlay");
    const child = el?.firstElementChild;
    if (!el || !child) return null;
    return {
      opacity: getComputedStyle(el).opacity,
      fill: getComputedStyle(child).backgroundColor,
    };
  });
}

/** Drawn marks on the current section's overlayer (iframe coordinates):
 *  one entry per saved highlight, with its fill and rects. */
export function marks(page: Page) {
  return page.evaluate(() => {
    const overlayer = window.__beepubReaderNG.core.getContents()[0].overlayer;
    const svg: SVGSVGElement | undefined = overlayer?.element;
    if (!svg) return [];
    return Array.from(svg.querySelectorAll("g")).map((g) => ({
      fill: g.getAttribute("fill"),
      rects: Array.from(g.querySelectorAll("rect")).map((r) => ({
        x: Number(r.getAttribute("x")),
        y: Number(r.getAttribute("y")),
        w: Number(r.getAttribute("width")),
        h: Number(r.getAttribute("height")),
      })),
    }));
  });
}

/** Two chapters of prose; chapter two carries print page markers the way
 *  publisher files do: an empty inline anchor (`<a id="page_43"/>`) inside
 *  a paragraph and an empty pagebreak span between paragraphs. */
export const PAGE_MARKERS_BOOK: Fixture = {
  file: "e2e-page-markers-book.epub",
  title: "Page Marker Gazette",
  readyText: "harbor office",
};

/** A six-page right-to-left comic (page four is a two-page spread), packed
 *  into a pre-paginated EPUB at ingest. An image book: no readyText. */
export const CBZ_BOOK: Fixture = {
  file: "e2e-violin-platform.cbz",
  title: "月台小提琴手",
  readyText: "",
  mimeType: "application/vnd.comicbook+zip",
};

/** A five-page right-to-left comic in a RAR4, whose files (p8 to p12) lie
 *  in it from p10 on, ComicInfo last. The pages are 310, 320, … wide. */
export const CBR_BOOK: Fixture = {
  file: "e2e-rain-lamp-clockmaker.cbr",
  title: "雨燈街鐘錶匠",
  readyText: "",
  mimeType: "application/vnd.comicbook-rar",
};

/** Four pages, 310, 320, … wide, in a solid 7z without a ComicInfo: the
 *  comic is called what its file is called. */
export const CB7_BOOK: Fixture = {
  file: "e2e-paper-kite-observatory.cb7",
  title: "e2e-paper-kite-observatory",
  readyText: "",
  mimeType: "application/x-cb7",
};

/** Two chapters in FB2, zipped, in windows-1251: a mark in the second
 *  leads to a note in a body of its own. */
export const FB2_BOOK: Fixture = {
  file: "e2e-lighthouse-map-edge.fb2.zip",
  title: "Маяк на краю карты",
  readyText: "Маяк на краю карты",
  mimeType: "application/zip",
};

/** Nine portrait pages of flat colours (no wide page), right to left:
 *  in double page the cover stands alone, then four pairs — every turn
 *  after the first is a pair turning to a pair. */
export const CURL_BOOK: Fixture = {
  file: "e2e-lantern-paper-planes.cbz",
  title: "燈籠巷的紙飛機",
  readyText: "",
  mimeType: "application/vnd.comicbook+zip",
};

/** Four pages converted from a fixed layout, as Calibre leaves a
 *  picture book: each a full-page picture (an img, or an svg sized by
 *  the viewport, every other page) positioned over an empty body,
 *  its text hidden in a span — nothing in the flow, and no declared
 *  layout. */
export const BACKGROUND_PAGES_BOOK: Fixture = {
  file: "e2e-river-lamp-picture-pages.epub",
  title: "河邊燈影繪本 二",
  readyText: "月光照在小河上",
};

/** Four pages of set text declared pre-paginated (the first with a small
 *  ornament above its text): a fixed-layout book that is not pictures. */
export const FIXED_LAYOUT_TEXT_BOOK: Fixture = {
  file: "e2e-fixed-layout-text-book.epub",
  title: "Tidewater Almanac of Long Evenings",
  readyText: "almanac keeper climbs the tide tower",
};

/** An image-only EPUB that declares no layout: 24 picture pages (each an
 *  <img> and its page number) between two text pages ahead (contents, a
 *  note) and two behind (the author, a colophon). */
export const REFLOWABLE_COMIC_BOOK: Fixture = {
  file: "e2e-harbour-crane-sketchbook.epub",
  title: "Harbour Crane Sketchbook",
  readyText: "",
};

/** Eight portrait pages of flat colours, left to right: the kosync spec's
 *  own comic, so the e-reader positions it pushes reach no other spec. */
export const KITE_BOOK: Fixture = {
  file: "e2e-saltfield-kite-postman.cbz",
  title: "鹽田風箏郵差",
  readyText: "",
  mimeType: "application/vnd.comicbook+zip",
};

/** Open an image book in the reader: BookReader parses it, finds the layout
 *  pre-paginated and hands it to the image pager. Resolves once the pager
 *  shows its restored page with every image on screen decoded. */
export async function openComic(page: Page, bookId: string) {
  await seedGesturesSeen(page);
  await page.goto(`/books/${bookId}/read`);
  await page.waitForFunction(() => !!window.__beepubReaderNG?.pager, null, {
    timeout: 30_000,
  });
  await expect
    .poll(() => page.evaluate(() => window.__beepubReaderNG.pager.loaded))
    .toBe(true);
}

/** The pager's position as the debug handle reports it. */
export function pagerState(page: Page) {
  return page.evaluate(() => {
    const p = window.__beepubReaderNG.pager;
    return {
      page: p.page as number,
      total: p.total as number,
      shown: p.shown as number[],
      twoPage: p.twoPage as boolean,
      shift: p.shift as boolean,
      padding: p.padding as number,
      mode: p.mode as string,
      flow: p.flow as string,
      rtl: p.rtl as boolean,
      scale: p.scale as number,
      cfi: p.cfi as string,
    };
  });
}

/** Pick an image-pager setting through the settings sheet. */
export async function setPagerSetting(
  page: Page,
  row:
    | "setting-pager-mode"
    | "setting-pager-direction"
    | "setting-pager-shift"
    | "setting-pager-turn",
  label: string,
) {
  await page.getByRole("button", { name: "Reader settings" }).click();
  await page.getByTestId(row).getByRole("button", { name: label }).click();
  await closeSettings(page);
}

/** Close the settings sheet and wait until the page takes a tap again:
 *  while the sheet fades out its backdrop is still in the way, and for a
 *  moment after it has gone the body is still shut to the pointer. */
async function closeSettings(page: Page) {
  await page.keyboard.press("Escape");
  await expect(
    page.locator('[data-slot="sheet-content"], [data-slot="sheet-overlay"]'),
  ).toHaveCount(0);
  await expect(page.locator("body")).not.toHaveCSS("pointer-events", "none");
}

/** Press a stepper row's + or − in the settings sheet `times` times. */
export async function stepPagerSetting(
  page: Page,
  setting: "Page padding",
  dir: "up" | "down",
  times = 1,
) {
  await page.getByRole("button", { name: "Reader settings" }).click();
  const name = `${dir === "up" ? "Increase" : "Decrease"} ${setting}`;
  for (let i = 0; i < times; i++)
    await page.getByRole("button", { name }).click();
  await closeSettings(page);
}

/** Run the web build as the iOS app: Capacitor reads
 *  `CapacitorCustomPlatform` first, and plugins without a native bridge
 *  fall back to their web implementations (Preferences → localStorage,
 *  Filesystem → IndexedDB). `settings` are seeded into localStorage. */
export function simulateApp(page: Page, settings: Record<string, string>) {
  return page.addInitScript((settings) => {
    (
      window as unknown as { CapacitorCustomPlatform: { name: string } }
    ).CapacitorCustomPlatform = { name: "ios" };
    for (const [k, v] of Object.entries(settings)) localStorage.setItem(k, v);
    // The stack is plain http, so the page is not a secure context and
    // lacks crypto.randomUUID (imports and highlights mint ids with it).
    // The app itself always runs in one (capacitor:// / https).
    if (typeof crypto.randomUUID !== "function") {
      crypto.randomUUID = () => {
        const b = crypto.getRandomValues(new Uint8Array(16));
        b[6] = (b[6] & 0x0f) | 0x40;
        b[8] = (b[8] & 0x3f) | 0x80;
        const h = Array.from(b, (x) => x.toString(16).padStart(2, "0")).join(
          "",
        );
        return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}` as ReturnType<
          typeof crypto.randomUUID
        >;
      };
    }
  }, settings);
}

/** Press the mouse at the first point and drag it through the others —
 *  real input, by CDP. (`page.mouse` cannot drag over a book: it looks for
 *  a drag-and-drop with a timer inside every frame, and in a frame without
 *  scripts no timer of its own ever fires. In WebKit, which has no CDP, a
 *  book's frame is one with scripts: frame-sandbox.ts.) */
export async function mouseDrag(
  page: Page,
  [start, ...points]: { x: number; y: number }[],
  steps = 4,
) {
  if (page.context().browser()?.browserType().name() !== "chromium") {
    await page.mouse.move(start.x, start.y);
    await page.mouse.down();
    for (const to of points) await page.mouse.move(to.x, to.y, { steps });
    await page.mouse.up();
    return;
  }
  const cdp = await page.context().newCDPSession(page);
  const send = (type: string, x: number, y: number, held: boolean) =>
    cdp.send("Input.dispatchMouseEvent", {
      type: type as "mouseMoved",
      x,
      y,
      button: type === "mouseMoved" && !held ? "none" : "left",
      buttons: held ? 1 : 0,
      clickCount: type === "mouseMoved" ? 0 : 1,
    });
  await send("mouseMoved", start.x, start.y, false);
  await send("mousePressed", start.x, start.y, true);
  let from = start;
  for (const to of points) {
    for (let i = 1; i <= steps; i++)
      await send(
        "mouseMoved",
        from.x + ((to.x - from.x) * i) / steps,
        from.y + ((to.y - from.y) * i) / steps,
        true,
      );
    from = to;
  }
  await send("mouseReleased", from.x, from.y, false);
  await cdp.detach();
}
