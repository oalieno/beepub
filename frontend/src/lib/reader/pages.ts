/**
 * The pages of a pre-paginated book, read from its spine. Each entry names
 * the image the page shows, so an image pager draws the pictures directly
 * instead of laying the wrapper XHTML out. A comic packed at ingest and a
 * bought image-only manga EPUB come out as the same list; the server's
 * /pages route computes the same thing for third-party clients.
 */
import type { Book } from "./core";
import type { BookLoader } from "./loaders/types";
import { isPictureText } from "./picture";
import * as CFI from "./vendor/foliate/epubcfi.js";

export type SpreadHint = "left" | "right" | "center" | null;

export interface PageEntry {
  /** Position in the page list (spine order). */
  index: number;
  /** Spine index the page is (a page is one spine item). */
  sectionIndex: number;
  /** The wrapper XHTML's path in the book. */
  href: string;
  /** The image's path in the book (of a PDF's page: the PDF's, and which
   *  page of it); null for a page without one. */
  image: string | null;
  /** Pixel size from the page's viewport meta, when it declares one. */
  width: number | null;
  height: number | null;
  spread: SpreadHint;
  linear: boolean;
  /** The page's body says nothing (see picture.ts): a picture, or blank. */
  picture: boolean;
  /** Point CFI of the page's body — the position the reader stores, in the
   *  same shape the current reader restores from. */
  cfi: string;
}

const IMG_RE = /<img\b[^>]*?\ssrc=["']([^"']+)["']/i;
const SVG_IMAGE_RE =
  /<(?:svg:)?image\b[^>]*?\s(?:xlink:)?href=["']([^"']+)["']/i;
const VIEWPORT_RE =
  /<meta\b[^>]*?\bname=["']viewport["'][^>]*?\bcontent=["']([^"']*)["']/i;
const SIZE_RE = /(width|height)\s*=\s*(\d+)/gi;

export function isPrePaginated(book: Pick<Book, "rendition">): boolean {
  return book.rendition?.layout === "pre-paginated";
}

/** The text of a page's body, entities decoded. As XHTML first; a page
 *  that does not parse as XML, as HTML. */
function bodyText(markup: string): string {
  if (!markup) return "";
  const parser = new DOMParser();
  let doc = parser.parseFromString(markup, "application/xhtml+xml");
  if (doc.getElementsByTagName("parsererror").length)
    doc = parser.parseFromString(markup, "text/html");
  return doc.body?.textContent ?? "";
}

function viewportSize(text: string): [number, number] | null {
  const meta = VIEWPORT_RE.exec(text);
  if (!meta) return null;
  const found: Record<string, number> = {};
  for (const m of meta[1].matchAll(SIZE_RE))
    found[m[1].toLowerCase()] = Number(m[2]);
  return found.width && found.height ? [found.width, found.height] : null;
}

function pageCfi(book: Book, index: number): string {
  return CFI.joinIndir(
    book.sections[index].cfi ?? CFI.fake.fromIndex(index),
    "/4",
  );
}

/** The book's pages in spine order. Sections are read through the loader
 *  as text; nothing is rendered. */
export async function readPages(
  book: Book,
  loader: BookLoader,
): Promise<PageEntry[]> {
  const pages: PageEntry[] = [];
  const results = await Promise.all(
    book.sections.map(async (section) => {
      try {
        return await loader.loadText(section.id);
      } catch {
        return null;
      }
    }),
  );
  book.sections.forEach((section, sectionIndex) => {
    const text = results[sectionIndex] ?? "";
    const match = IMG_RE.exec(text) ?? SVG_IMAGE_RE.exec(text);
    let image: string | null = null;
    if (match) {
      const raw = match[1].split("#")[0].split("?")[0];
      image = section.resolveHref ? section.resolveHref(raw) : raw;
    }
    const size = viewportSize(text);
    const spread = (section as { pageSpread?: SpreadHint }).pageSpread ?? null;
    pages.push({
      index: pages.length,
      sectionIndex,
      href: section.id,
      image,
      width: size?.[0] ?? null,
      height: size?.[1] ?? null,
      spread,
      linear: section.linear !== "no",
      picture: isPictureText(bodyText(text)),
      cfi: pageCfi(book, sectionIndex),
    });
  });
  return pages;
}

/**
 * The PDF a book's pages are drawn from, and its pages. The server gives a
 * PDF as an EPUB with a document for every page; that EPUB names the PDF in
 * its manifest, and pages.json beside it holds the pages' sizes, so that
 * the documents need not be read. `text` is the file with all of its text,
 * when there is any: a scanned PDF has none, nor does a copy made before
 * the text's places were kept. Null for any other book.
 */
export async function pdfPages(
  book: Book,
  loader: BookLoader,
): Promise<{ pdf: string; pages: PageEntry[]; text: string | null } | null> {
  const manifest = book.resources?.manifest;
  const pdf = manifest?.find(
    (item) => item.mediaType === "application/pdf",
  )?.href;
  if (!pdf) return null;
  const beside = (name: string) => pdf.replace(/[^/]*$/, name);
  const list = await loader.loadText(beside("pages.json"));
  // (An EPUB may carry a PDF of its own, as an attachment.)
  if (!list) return null;
  const { pages: sizes } = JSON.parse(list) as { pages: [number, number][] };
  const pages = sizes.map(([width, height], index) => ({
    index,
    sectionIndex: index,
    href: book.sections[index].id,
    image: `${pdf}#page=${index + 1}`,
    width,
    height,
    spread: null,
    linear: true,
    picture: false,
    cfi: pageCfi(book, index),
  }));
  const text = beside("text.json");
  const hasText = manifest?.some((item) => item.href === text);
  return { pdf, pages, text: hasText ? text : null };
}

/**
 * The pages a comic shows: those with a picture to draw. A text page
 * without one — a manga's table of contents, credits, colophon — is not
 * one of its pages (the pager draws pictures only); a text page with a
 * picture is. Null when the book is no comic after all: a page that says
 * nothing has no picture either (a text book's blank separator), or no
 * page has one. Positions stay good: a page is still its spine item.
 */
export function comicPages(pages: readonly PageEntry[]): PageEntry[] | null {
  if (pages.some((p) => p.picture && !p.image)) return null;
  const shown = pages.filter((p) => p.image);
  if (!shown.length) return null;
  return shown.map((p, index) => ({ ...p, index }));
}

/** Whether a page is wider than tall — a two-page spread scanned as one
 *  image, shown alone. Unknown sizes count as portrait. A wide picture
 *  the book places on the left or right of a pair is one page, not two:
 *  it pairs, and lies in its half like any other page. */
export function isWide(
  page: Pick<PageEntry, "width" | "height" | "spread">,
): boolean {
  if (page.spread === "left" || page.spread === "right") return false;
  return page.width != null && page.height != null && page.width > page.height;
}

/**
 * Group pages into what one screen shows, in reading order. Single-page
 * layout: one page per screen. Two-page layout follows the rule shared
 * with KOReader: the first page (the cover) alone, a wide page alone, and
 * portrait pages paired. The spread hints commercial EPUBs carry do not
 * decide the pairs — the owner asked for pairs on any screen, and a book
 * whose hints disagree with its pages would otherwise never pair at all —
 * except that a wide picture hinted left or right is a page of one
 * (isWide).
 *
 * `shift` moves the pairing by one page (Tachidesk's "shift double
 * pages"): the first page joins the second instead of standing alone, for
 * a book whose cover is not in the file or whose pairs come out staggered.
 *
 * Each group lists its pages in reading order; `displayOrder` turns that
 * into left-to-right for the screen.
 */
export function buildSpreads(
  pages: readonly PageEntry[],
  twoPage: boolean,
  rtl: boolean,
  shift = false,
): PageEntry[][] {
  if (!twoPage) return pages.map((p) => [p]);
  void rtl;
  const out: PageEntry[][] = [];
  let i = 0;
  while (i < pages.length) {
    const p = pages[i];
    const q = pages[i + 1];
    const alone = (i === 0 && !shift) || isWide(p) || !q || isWide(q);
    if (alone) {
      out.push([p]);
      i += 1;
    } else {
      out.push([p, q]);
      i += 2;
    }
  }
  return out;
}

/** A spread's pages left-to-right on screen. */
export function displayOrder<T>(spread: T[], rtl: boolean): T[] {
  return rtl ? [...spread].reverse() : spread;
}

/**
 * The halves of a two-page screen, in reading order: a pair's pages, or
 * a portrait page alone in the half a book gives it, the other bare (null)
 * — the cover where the first page of a pair goes second, any other
 * page where the first goes. It is the size of a page of a pair, not of
 * the screen, and turns like one. A wide page, and any page on a
 * one-page screen, has the screen to itself (the spread as it is).
 */
export function halves(
  spread: PageEntry[],
  twoPage: boolean,
  shift = false,
): (PageEntry | null)[] {
  if (!twoPage || spread.length !== 1 || isWide(spread[0])) return spread;
  return spread[0].index === 0 && !shift
    ? [null, spread[0]]
    : [spread[0], null];
}

export function spreadIndexOf(
  spreads: readonly PageEntry[][],
  pageIndex: number,
): number {
  const at = spreads.findIndex((s) => s.some((p) => p.index === pageIndex));
  return at >= 0 ? at : 0;
}

/** Reading progress of a page across the book, 0..100 — the last page is
 *  100 so a finished comic reads as finished. */
export function pagePercent(pageIndex: number, total: number): number {
  if (total <= 1) return 100;
  return Math.min(100, Math.max(0, (pageIndex / (total - 1)) * 100));
}

export function pageFromPercent(pct: number, total: number): number {
  if (total <= 1) return 0;
  const clamped = Math.min(100, Math.max(0, pct));
  return Math.round((clamped / 100) * (total - 1));
}

/** How the pager shows a book (Tachidesk's set): one page per screen,
 *  two side by side, or a continuous strip — vertical with gaps,
 *  horizontal with gaps (reading-direction aware), or webtoon (vertical,
 *  edge to edge, no gaps). */
export type PagerMode =
  "single" | "double" | "vertical" | "horizontal" | "webtoon";
/** Reading direction: the book's own, or forced either way. */
export type PagerDirection = "auto" | "ltr" | "rtl";
/** How a paged (single / double) book turns: the next page at once, or a
 *  sheet lifted by its corner and curled over the spine. */
export type PagerTurn = "instant" | "curl";
