/**
 * ReaderCore — the glue between a parsed `book` and the paginator. It
 * replaces foliate's view.js with only what BeePub needs: open, navigate,
 * style, and report relocations as CFIs.
 *
 * It owns no geometry. The paginator's container rect and CSS variables
 * are the only size inputs; positions are intents (Range / fraction) that
 * the paginator re-derives after every layout change. Nothing in this file
 * stores a scroll offset or waits on a timer (.docs/reader-ng.md §2 ①–⑦).
 *
 * Browser-only: the paginator module defines a custom element at import
 * time, so consumers must import this file dynamically from onMount.
 */
import "./vendor/foliate/paginator.js";
import { EPUB } from "./vendor/foliate/epub.js";
import * as CFI from "./vendor/foliate/epubcfi.js";
import { normalizeCFI } from "./cfi";
import { Overlayer } from "./vendor/foliate/overlayer.js";
import { searchMatcher } from "./vendor/foliate/search.js";
import { textWalker } from "./vendor/foliate/text-walker.js";
import type { BookLoader } from "./loaders/types";
import { sectionDirection, type SectionDirection } from "./direction";
import { SectionLoadError, isSectionLoadError } from "./load-error";
import { keepHangingIndents } from "./indents";
import { keepInert } from "./inert";
import { measureByPage } from "./page-units";
import { ImagePrefetcher } from "./prefetch";
import { CoverSlide, type SlideEvent } from "./slide";
import { ScrollStrip, type StripLayout, type StripRelocation } from "./strip";
import {
  OWN_LAYOUT_ATTR,
  TCY_CSS,
  cfiFromRange,
  combineShortNumbers,
  forwardStart,
  tcyFilter,
  unwrapBoundaries,
  wholeText,
} from "./tcy";
import { openBoxes } from "./unbox";

export type OverlayerInstance = InstanceType<typeof Overlayer>;

// ---------------------------------------------------------------- contracts

/** Navigation target as the paginator consumes it. `anchor` is a fraction
 *  of the section, or a function of the loaded document yielding the
 *  Range/Element to scroll to. */
export interface NavTarget {
  index: number;
  anchor?: number | ((doc: Document) => Range | Element | number | null);
}

export interface TocItem {
  label: string;
  href: string;
  subitems?: TocItem[] | null;
}

export interface BookSection {
  id: string;
  load(): Promise<string>;
  unload(): void;
  createDocument(): Promise<Document>;
  size: number;
  cfi?: string;
  linear?: string;
  resolveHref?(href: string): string;
}

/** The parser-side contract (foliate's `book`). Only the members the core
 *  touches are typed; a future TXT/CBZ parser implements this shape. */
export interface Book {
  sections: BookSection[];
  dir?: string;
  toc?: TocItem[];
  metadata?: {
    title?: unknown;
    language?: string | string[];
    [key: string]: unknown;
  };
  rendition?: { layout?: string };
  resources?: { manifest?: { href: string; mediaType?: string }[] };
  resolveCFI(cfi: string): NavTarget;
  resolveHref(href: string): NavTarget | null;
  isExternal?(href: string): boolean;
  destroy?(): void;
}

/** The renderer-side contract (foliate `<foliate-paginator>`). */
export interface PaginatorElement extends HTMLElement {
  open(book: Book): void;
  goTo(target: NavTarget): Promise<void>;
  prev(distance?: number): Promise<void>;
  next(distance?: number): Promise<void>;
  setStyles(styles: string | [string, string]): void;
  /** It measures its boxes as laid out rather than as drawn (one drawn
   *  under a transform). */
  untransformed?: boolean;
  /** Which way a section it has loaded runs (vendored addition; without
   *  it the paginator reads the section's styles itself). */
  directionOf?: (doc: Document) => SectionDirection;
  getContents(): {
    index: number;
    doc: Document;
    overlayer?: OverlayerInstance;
  }[];
  /** What open() stores: the spine, and the book's page progression. */
  sections: BookSection[];
  bookDir?: string;
  /** No page before / after the one on screen in the whole book. */
  readonly atStart: boolean;
  readonly atEnd: boolean;
  /** The page on screen and the section's page count, as the paginator
   *  counts them: a blank page pads each end, so text pages run from 1
   *  to pages − 2. Both throw before the first render. */
  readonly page: number;
  readonly pages: number;
  scrollToAnchor(
    anchor: Range | Element | number,
    select?: boolean,
  ): Promise<void>;
  /** Load the section on screen again, landing on `anchor`; `styles`
   *  become the injected styles of the new document (vendored addition). */
  reload(
    anchor: NavTarget["anchor"],
    styles?: string | [string, string],
  ): Promise<void>;
  destroy(): void;
}

export interface Relocation {
  /** 'page' | 'snap' | 'scroll' (user moves) · 'navigation' | 'anchor' |
   *  'selection' (programmatic). */
  reason: string;
  index: number;
  /** Position within the section, 0..1. */
  fraction: number;
  /** One page as a fraction of the section (paginated only). */
  size?: number;
  range: Range | null;
  /** Range CFI of the visible text. */
  cfi: string;
  /** Point CFI of where the visible text starts — the reading position
   *  as the current reader stores it. */
  startCfi: string;
}

/** Layout parameters. Each maps to one paginator attribute, which the
 *  paginator turns into a CSS custom property it reads back at render —
 *  JS declares, CSS decides. */
export interface LayoutParams {
  /** Inline-axis padding (and the column gap), px. The paginator also
   *  accepts a percent of the container; BeePub always sends px so the
   *  value survives container resizes without a re-push. */
  gap?: number;
  /** Block-axis outer margin, px. */
  margin?: number;
  /** Max text column width, px. */
  maxInlineSize?: number;
  /** Max text column height, px. */
  maxBlockSize?: number;
  maxColumnCount?: number;
}

/** How a page turn moves. The reader offers three: "fade" (the page fades
 *  out, the next one fades in — the default), "slide" (one page
 *  slides over the other, following the finger; taps and keys play the
 *  same slide on their own — see slide.ts) and "curl" (the same two
 *  sheets, the upper one folded over the spine by its corner instead of
 *  slid away — curl.ts). "instant" is a bare jump
 *  with no animation, reachable only through the `?turn=instant` session
 *  override — tests and probes read the page right after a turn.
 *
 *  "scroll" is no page turn at all: the book is one strip of chapters
 *  scrolled by the browser (strip.ts), and the paginator stands aside. */
export type PageTurnMode = "fade" | "slide" | "curl" | "instant" | "scroll";

/** The fade of a page turn: out, jump, in. Short enough to read as a
 *  blink of the page rather than a wait. */
const FADE_OUT_MS = 40;
const FADE_IN_MS = 100;
/** The paginator drops turns for this long after one (its own lock). */
const TURN_LOCK_MS = 100;
/** How long after reaching the paginator a turn can still be inside that
 *  lock (timers run late) rather than inside a chapter load. */
const TURN_LOCK_SLACK_MS = TURN_LOCK_MS + 50;

function prefersReducedMotion(): boolean {
  try {
    return !!globalThis.matchMedia?.("(prefers-reduced-motion: reduce)")
      .matches;
  } catch {
    return false;
  }
}

export interface ReaderCoreHandlers {
  /** A section is rendered and about to be laid out. `vertical`: which
   *  way it will be. */
  onload?: (detail: {
    doc: Document;
    index: number;
    vertical: boolean;
  }) => void;
  onrelocate?: (detail: Relocation) => void;
  /** A section's overlayer (SVG over the iframe, redrawn by the paginator
   *  after every expand) is ready — fires after `onload` for the same
   *  section. */
  onoverlayer?: (detail: {
    doc: Document;
    index: number;
    overlayer: OverlayerInstance;
  }) => void;
  /** An internal link was activated in section `index` (`href` already
   *  resolved against the section). Return true to take it over;
   *  otherwise the core navigates to it. External links open in a new
   *  tab and never reach this. */
  onlink?: (detail: {
    href: string;
    index: number;
    anchor: HTMLAnchorElement;
  }) => boolean | void;
  /** A destination whose section has to be loaded is being waited for
   *  (true), or the wait is over (false: it arrived, failed, or was
   *  abandoned). The page shown, and everything reported of it, is the
   *  one the reader came from until the destination has loaded. */
  onpending?: (waiting: boolean) => void;
  /** A destination's section could not be loaded (see SectionLoadError;
   *  never for the book's first page — open() just rejects). The reader
   *  is where it was; `retry()` asks for that destination again. */
  onloadfail?: (detail: { index: number }) => void;
  /** A rendered section's document is gone while the reader reads on
   *  (the scroll strip let a chapter go, or was built anew): whatever
   *  was attached to its overlayer goes with it. */
  onsectiongone?: (detail: { doc: Document; index: number }) => void;
  /** What `onloadfail` reported is over without the reader having
   *  asked again: the chapter the scroll strip was waiting for at its
   *  end has joined. */
  onloadrecover?: () => void;
  /** The rendered sections were laid out again where they stand (the
   *  scroll strip took new styles or a new screen size in place): what
   *  the integration layer has placed by their text has to follow. */
  onreflow?: () => void;
  /** One more section's document is in memory (see sectionAvailable). */
  onavailable?: () => void;
  /** A section loaded into one of the slide's ghosts (the inert
   *  renderings of the pages a turn away — slide.ts), before it is laid
   *  out. It has had the core's own per-section adjustments; whatever
   *  the integration layer does to a live section's look at `onload`
   *  belongs here too, and the ghosts' layout (setGhostLayout) for the
   *  writing mode reported. */
  onghostload?: (detail: {
    doc: Document;
    index: number;
    vertical: boolean;
  }) => void;
  /** A ghost's overlayer for the section it shows (`ghost` tells the
   *  ghosts apart) — or null once that ghost is gone, or, with no ghost
   *  named, all of them are. */
  onghostoverlayer?: (
    detail: {
      doc: Document;
      index: number;
      overlayer: OverlayerInstance;
    } | null,
    ghost?: object,
  ) => void;
}

/** The reader's say over a book's writing direction: the book's own, or
 *  forced horizontal / vertical (CJK books). */
export type WritingMode = "auto" | "horizontal" | "vertical";

/** One search hit: where it is and the text around it. */
export interface SearchHit {
  index: number;
  cfi: string;
  excerpt: string;
}

/** number = section index · string = CFI or href · object = section +
 *  fraction within it. */
export type NavInput = string | number | { index: number; fraction?: number };

// ------------------------------------------------------------------ helpers

function languageInfo(lang: string | string[] | undefined) {
  const first = Array.isArray(lang) ? lang[0] : lang;
  if (!first)
    return {} as { canonical?: string; isCJK?: boolean; direction?: string };
  try {
    const canonical = Intl.getCanonicalLocales(first)[0];
    const locale = new Intl.Locale(canonical);
    const isCJK = ["zh", "ja", "ko"].includes(locale.language);
    const info = locale as unknown as {
      getTextInfo?: () => { direction?: string };
      textInfo?: { direction?: string };
    };
    const direction = (info.getTextInfo?.() ?? info.textInfo)?.direction;
    return { canonical, isCJK, direction };
  } catch {
    return {};
  }
}

/**
 * The point at the first non-whitespace character at or after the start
 * of `range` (its start as-is when that is not a text node, or only
 * whitespace follows). A visible range routinely starts on the space a
 * line broke at, whose zero-width box hangs at the end of the previous
 * page: a position recorded there — or navigated to — lands one page
 * early. Positions are recorded and restored through this.
 *
 * The text node is read as the book wrote it (`wholeText`): where a
 * forced vertical layout wrapped a short number, the skip runs on across
 * the wrapper exactly as it does through the unsplit node, and the point
 * is named by the piece that holds the character it stands before.
 */
function textStart(range: Range): Range {
  const point = unwrapBoundaries(range).cloneRange();
  point.collapse(true);
  const node = point.startContainer;
  if (node.nodeType !== Node.TEXT_NODE) return point;
  const whole = wholeText(node, point.startOffset);
  const { text } = whole;
  let i = whole.offset;
  while (i < text.length && /\s/.test(text[i])) i++;
  if (i >= text.length) i = whole.offset;
  const at = whole.at(i);
  if (at.node !== node || at.offset !== point.startOffset) {
    point.setStart(at.node, at.offset);
    point.collapse(true);
  }
  return point;
}

/** A navigation target whose anchor resolves to a collapsed Range is
 *  moved off leading whitespace (see textStart). */
function withTextStart(target: NavTarget): NavTarget {
  const { anchor } = target;
  if (typeof anchor !== "function") return target;
  return {
    ...target,
    anchor: (doc) => {
      const result = anchor(doc);
      // Cross-realm: the section's Range class is not this window's.
      return result &&
        typeof result === "object" &&
        "collapsed" in result &&
        (result as Range).collapsed
        ? textStart(result as Range)
        : result;
    },
  };
}

const ATTR_FOR: Record<keyof LayoutParams, string> = {
  gap: "gap",
  margin: "margin",
  maxInlineSize: "max-inline-size",
  maxBlockSize: "max-block-size",
  maxColumnCount: "max-column-count",
};

function attrValue(key: keyof LayoutParams, value: number): string {
  switch (key) {
    case "maxColumnCount":
      return String(value);
    default:
      return `${value}px`;
  }
}

/**
 * The rules that force a writing mode on a section. They go last in the
 * document, important, and behind an id-weight selector, so they beat the
 * book's own rules whatever those weigh.
 *
 * The root and the body carry the mode — the paginator lays the section
 * out by the body's computed writing mode. Everything below inherits it:
 * a book that sets its writing mode on an inner container (`div.main`,
 * `.chapter-body`) instead of the body would otherwise keep a vertical
 * block inside a horizontal page (or the reverse), cut off at the page
 * edge. Inheriting is what an element does when nothing is declared, so
 * ruby, tate-chu-yoko runs, pictures and tables behave as they do in a
 * book written that way to begin with. The direction is pinned along
 * with it: these are CJK books, and a stray `direction: rtl` would run
 * the columns against the page turns.
 */
function writingModeCss(mode: WritingMode): string {
  if (mode === "auto") return "";
  const value = mode === "vertical" ? "vertical-rl" : "horizontal-tb";
  // The rules stand down while the root wears OWN_LAYOUT_ATTR: how the
  // core reads which text the book itself set vertically (#combineNumbers).
  const root = `:root:not(#beepub-writing-mode):not([${OWN_LAYOUT_ATTR}])`;
  return `
${root}, ${root} body {
  writing-mode: ${value} !important;
  direction: ltr !important;
}
${root} body * { writing-mode: inherit !important; }${
    mode === "vertical" ? TCY_CSS : ""
  }`;
}

// ------------------------------------------------------------------- plates

const PLATE_ATTR = "data-beepub-plate";

/**
 * An illustration alone in its paragraph, in vertical text, is centred
 * along the column (top to bottom on the page). The paragraph also loses
 * its line height: the strut beside a page-wide image would make the line
 * wider than the page and push the image off it.
 */
const PLATE_CSS = `
[${PLATE_ATTR}] {
  text-align: center !important;
  text-indent: 0 !important;
  line-height: 0 !important;
}`;

/** Mark the paragraphs that hold one image and no text. Attributes only,
 *  so every CFI reads the section as before. */
function markPlates(doc: Document) {
  for (const el of Array.from(doc.body.querySelectorAll("img, svg"))) {
    const block = el.parentElement;
    if (!block || block === doc.body || block.childElementCount !== 1) continue;
    if (/\S/.test(block.textContent ?? "")) continue;
    const display = doc.defaultView?.getComputedStyle(block).display;
    if (display === "block") block.setAttribute(PLATE_ATTR, "");
  }
}

const LEAD_ATTR = "data-beepub-lead";
const LEAD_CSS = `
[${LEAD_ATTR}] {
  margin-block: 0 !important;
  padding-block: 0 !important;
  border-block: 0 !important;
  min-block-size: 0 !important;
  line-height: 0 !important;
}`;

/** A section that opens with a picture: the empty elements before it (a
 *  heading kept for the table of contents, a blank paragraph) take no
 *  room. A picture as large as the page did not fit after them, and the
 *  section began with an empty page. */
function markLeads(doc: Document) {
  const picture = doc.body.querySelector("img, svg");
  if (!picture) return;
  const before: Element[] = [];
  const walker = doc.createTreeWalker(doc.body, 5 /* elements and text */);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (node === picture) break;
    if (node.nodeType === 1) {
      const el = node as Element;
      if (el.matches("hr, video, audio, canvas, object, table")) return;
      if (!el.contains(picture)) before.push(el);
    } else if (
      /\S/.test((node as Text).data) &&
      !node.parentElement?.closest("style, script")
    )
      return;
  }
  for (const el of before) el.setAttribute(LEAD_ATTR, "");
}

// ----------------------------------------------------------------- sections

/**
 * Let more than one paginator hold a section. The parser's loader mints
 * a section's blob URL on load and revokes it on unload, and its count
 * of repeated loads of one section is not balanced (a second holder's
 * unload can revoke the URL the first is still showing). With the live
 * paginator and the slide's ghost both loading sections, every load and
 * unload is counted here instead: the parser sees one load when the
 * first holder arrives and one unload when the last has left.
 */
function shareSections(sections: BookSection[]) {
  for (const section of sections) {
    const load = section.load.bind(section);
    const unload = section.unload.bind(section);
    let holders = 0;
    let pending: Promise<string> | null = null;
    let loaded = false;
    section.load = () => {
      holders++;
      if (!pending) {
        const p: Promise<string> = Promise.resolve().then(load);
        pending = p;
        loaded = false;
        p.then(
          () => {
            if (pending !== p) return;
            // Everyone who asked has gone again (a destination given up
            // while it loaded): the parser's load is given back now.
            if (holders === 0) {
              pending = null;
              unload();
            } else loaded = true;
          },
          // A failed load is nobody's to unload, and the next one retries.
          () => {
            if (pending !== p) return;
            pending = null;
            holders = 0;
          },
        );
      }
      return pending;
    };
    section.unload = () => {
      if (holders === 0) return;
      if (--holders > 0) return;
      // Still on its way: unloaded when it lands, unless someone has
      // asked for it again by then (who joins the same load).
      if (!loaded) return;
      pending = null;
      loaded = false;
      unload();
    };
  }
}

// --------------------------------------------------------------------- core

const VERTICAL_RL = /writing-mode\s*:\s*vertical-rl/i;
const CSS_BLOCK = /([^{}]+)\{([^{}]*)\}/g;
const ROOT_TAG = /<(html|body)\b([^>]*)>/gi;

/** Classes on the section's html and body tags. */
function classesOfRoot(markup: string): Set<string> {
  const out = new Set<string>();
  for (const m of markup.matchAll(ROOT_TAG)) {
    const cls = /\bclass\s*=\s*["']([^"']*)["']/i.exec(m[2]);
    for (const c of cls?.[1].split(/\s+/) ?? []) if (c) out.add(c);
  }
  return out;
}

/** Inline style attributes on the html and body tags, as declarations
 *  the selector-free path below accepts. */
function inlineRootStyles(markup: string): string[] {
  const out: string[] = [];
  for (const m of markup.matchAll(ROOT_TAG)) {
    const style = /\bstyle\s*=\s*["']([^"']*)["']/i.exec(m[2]);
    if (style) out.push(`body{${style[1]}}`);
  }
  return out;
}

function styleBlocks(markup: string): string[] {
  return [...markup.matchAll(/<style\b[^>]*>([\s\S]*?)<\/style>/gi)].map(
    (m) => m[1],
  );
}

/** The hrefs of the stylesheets the markup links. */
function linkedSheets(markup: string): string[] {
  const out: string[] = [];
  for (const m of markup.matchAll(/<link\b([^>]*)>/gi)) {
    const rel = /\brel\s*=\s*["']([^"']*)["']/i.exec(m[1])?.[1] ?? "";
    if (!/(^|\s)stylesheet(\s|$)/i.test(rel) || /alternate/i.test(rel))
      continue;
    const href = /\bhref\s*=\s*["']([^"']*)["']/i.exec(m[1])?.[1];
    if (href) out.push(href.split("#")[0]);
  }
  return out;
}

/** The sheets a CSS text imports, as written. */
function importsOf(css: string): string[] {
  const text = css.replace(/\/\*[\s\S]*?\*\//g, "");
  return [
    ...text.matchAll(/@import\s+(?:url\(\s*)?["']?([^"')\s;]+)["']?/gi),
  ].map((m) => m[1]);
}

/** A text of the book, or null when it cannot be loaded. */
async function loadQuiet(
  loader: BookLoader,
  href: string | undefined,
): Promise<string | null> {
  if (!href) return null;
  try {
    return await loader.loadText(href);
  } catch {
    return null;
  }
}

/** The linear section with the most text by the library's count (the
 *  first of equals); null when there is no count to go by. */
function heaviestLinear(
  sections: readonly { linear?: string }[],
  weights: readonly number[] | null,
): number | null {
  let best: number | null = null;
  let most = 0;
  weights?.forEach((weight, index) => {
    if (sections[index] && sections[index].linear !== "no" && weight > most) {
      best = index;
      most = weight;
    }
  });
  return best;
}

/** `href` resolved against the book path `base` (the parser's own rule). */
function resolvePath(href: string, base: string): string {
  try {
    const root = "https://invalid.invalid/";
    const url = new URL(href, root + base);
    url.search = "";
    return decodeURI(url.href.replace(root, ""));
  } catch {
    return href;
  }
}

/**
 * Whether the CSS text has a vertical-rl rule that applies to the body:
 * a selector made only of html/body/:root/* (with an optional descendant
 * step), or such a selector qualified by classes the root actually
 * wears. A rule on an inner element, or on a class the body lacks, is
 * not the book's writing mode.
 */
function verticalBodyRule(css: string, rootClasses: Set<string>): boolean {
  const text = css.replace(/\/\*[\s\S]*?\*\//g, "");
  for (const m of text.matchAll(CSS_BLOCK)) {
    if (!VERTICAL_RL.test(m[2])) continue;
    // An at-rule prelude (`@charset ...;`, `@media (...) {`) may precede
    // the selector in the capture.
    const selectors = m[1].split(/[{};]/).pop()?.split(",") ?? [];
    for (const raw of selectors) {
      const selector = raw.trim();
      if (!selector || selector.startsWith("@")) continue;
      if (selectorReachesBody(selector, rootClasses)) return true;
    }
  }
  return false;
}

/**
 * Whether most of a section's text sits in elements its styles set
 * vertical: a book that sets its writing mode on an inner container
 * (`div.main`, `.chapter-body`) rather than the body, which no rule
 * reaching the body tells of. The markup is parsed, not rendered — the
 * vertical rules' selectors are matched against it and inline styles
 * read; the cascade is not weighed (a later horizontal rule on the same
 * element is not seen).
 */
function mostTextVertical(markup: string, css: readonly string[]): boolean {
  let body: HTMLElement | null = null;
  try {
    body = new DOMParser().parseFromString(markup, "text/html").body;
  } catch {
    return false;
  }
  if (!body) return false;
  const size = (el: Element) =>
    (el.textContent ?? "").replace(/\s+/g, "").length;
  const total = size(body);
  if (!total) return false;
  const marked = new Set<Element>();
  for (const el of Array.from(body.querySelectorAll("[style]")))
    if (VERTICAL_RL.test(el.getAttribute("style") ?? "")) marked.add(el);
  for (const text of css) {
    const clean = text.replace(/\/\*[\s\S]*?\*\//g, "");
    for (const m of clean.matchAll(CSS_BLOCK)) {
      if (!VERTICAL_RL.test(m[2])) continue;
      for (const raw of m[1].split(/[{};]/).pop()?.split(",") ?? []) {
        const selector = raw.trim();
        if (!selector || selector.startsWith("@")) continue;
        try {
          for (const el of Array.from(body.querySelectorAll(selector)))
            marked.add(el);
        } catch {
          // (A selector the parser does not take: a pseudo-element.)
        }
      }
    }
  }
  let vertical = 0;
  for (const el of marked) {
    let up = el.parentElement;
    while (up && !marked.has(up)) up = up.parentElement;
    if (!up) vertical += size(el);
  }
  return vertical * 2 > total;
}

const COMPOUND = /^(html|body|:root|\*)?((?:\.[\w-]+)*)$/;

function selectorReachesBody(
  selector: string,
  rootClasses: Set<string>,
): boolean {
  const parts = selector.split(/\s*>\s*|\s+/).filter(Boolean);
  if (parts.length === 0 || parts.length > 2) return false;
  if (parts.length === 2 && !/^(html|:root|\*)/.test(parts[0])) return false;
  for (const part of parts) {
    const m = COMPOUND.exec(part);
    if (!m) return false;
    // A bare `.vrtl` compound may sit on the body; a bare element other
    // than html/body/:root/* never does (COMPOUND rejects those).
    if (!m[1] && !m[2]) return false;
    for (const cls of m[2].split(".").filter(Boolean)) {
      if (!rootClasses.has(cls)) return false;
    }
  }
  return true;
}

export class ReaderCore {
  readonly paginator: PaginatorElement;
  book: Book | null = null;
  /** The page the reader is on. In the slide mode that is the page the
   *  sheets show: for a moment after a turn, a ghost's (its range is
   *  then in the ghost's document), until the live paginator has made
   *  the same turn and its own report of the page replaces it. */
  lastLocation: Relocation | null = null;
  /** What the live paginator last reported of itself. */
  #liveLocation: Relocation | null = null;
  /** Whether the current section is laid out vertically, and whether its
   *  own columns run leftward: directionOf() its document. */
  vertical = false;
  sectionRtl = false;
  #directions = new WeakMap<Document, SectionDirection>();
  pageTurn: PageTurnMode = "fade";
  /** The writing direction asked for (see setWritingMode). */
  writingMode: WritingMode = "auto";

  #styles: string | [string, string] = "";
  /** The book's own text has been seen running vertically — in its
   *  stylesheets at load, or in a section rendered as the book wrote it. */
  #nativeVertical = false;
  #handlers: ReaderCoreHandlers;
  #language: ReturnType<typeof languageInfo> = {};

  /** The language the book says it is in ("zh-TW", "en"…), or null. */
  get language(): string | null {
    return this.#language.canonical ?? null;
  }
  #pristineDocs = new Map<number, Promise<Document | null>>();
  /** Warms the images of the sections around the one on screen. */
  #prefetch: ImagePrefetcher | null = null;
  #prefetchIndex = -1;
  /** Direction inferred for a book that declares no page progression:
   *  leftward once vertical text (or rtl columns) has been seen — in its
   *  stylesheets or first section at load, or in any section rendered
   *  since. Sticky for the session, so a horizontal illustration plate
   *  cannot flip the mapping back (and forth) the way a per-section
   *  reading did. */
  #inferredLeftward = false;
  /** The one writing mode a CJK book (or one written vertically) is laid
   *  out in when the reader asks for none: settled at load, the same for
   *  every section, every open (see #resolveWritingMode). */
  #resolvedMode: Exclude<WritingMode, "auto"> | null = null;

  // A faded page turn in progress (see #turn).
  #fadeTimer: ReturnType<typeof setTimeout> | null = null;
  #fadeAnimation: Animation | null = null;
  /** Bumped whenever the fade is abandoned, so a turn still in the
   *  paginator's hands finds it is no longer the one being waited on. */
  #fadeGeneration = 0;
  /** The turn has gone to the paginator; its page is not on screen yet. */
  #awaitingPage = false;
  #turning = false;
  #turnStartedAt = 0;
  #turnAskedAt = 0;
  #queuedTurn: 1 | -1 | null = null;

  /** The slide mode's further renderings and their layers (slide.ts);
   *  only there while the mode is "slide" and a reflowable book is open. */
  #slide: CoverSlide | null = null;
  /** The scroll mode's renderer (strip.ts): there while the mode is
   *  "scroll" and a reflowable book is open, and then the one in force —
   *  the paginator is hidden and what it says of itself is not heard.
   *  Public for probes and tests. */
  strip: ScrollStrip | null = null;
  #stripLayout: StripLayout = {
    marginX: 0,
    marginY: 0,
    measure: 720,
    verticalMeasure: 720,
  };
  /** The styles and layout the strip's chapters were last built with. */
  #stripLook = "";
  #stripLookTimer: ReturnType<typeof setTimeout> | null = null;
  /** A turn asked for while one the slide could not show was fading. */
  #afterFade: 1 | -1 | null = null;
  #container: HTMLElement;
  #pageColor = "";

  /** Bumped by every destination that has to be waited for, and by
   *  whatever abandons one: the latest intent is the only one served. */
  #nav = 0;
  /** A destination is being waited for; `dir` is the page turn it is (0:
   *  a jump). */
  #waiting: { dir: 1 | -1 | 0 } | null = null;
  /** The last destination that could not be loaded (see retry). */
  #failed: NavTarget | null = null;
  /** The end of the scroll strip whose next chapter could not be
   *  loaded, when that is the failure last reported (see retry). */
  #seam: { index: number; dir: 1 | -1 } | null = null;

  constructor(container: HTMLElement, handlers: ReaderCoreHandlers = {}) {
    this.#handlers = handlers;
    this.#container = container;
    this.paginator = document.createElement(
      "foliate-paginator",
    ) as unknown as PaginatorElement;
    this.paginator.directionOf = this.directionOf;
    this.paginator.addEventListener("load", (e) =>
      this.#onLoad((e as CustomEvent).detail),
    );
    this.paginator.addEventListener("relocate", (e) =>
      this.#onRelocate((e as CustomEvent).detail),
    );
    this.paginator.addEventListener("create-overlayer", (e) =>
      this.#onCreateOverlayer((e as CustomEvent).detail),
    );
    container.append(this.paginator);
  }

  /** Parse the book through `loader` and hand it to the paginator.
   *  Nothing is displayed until goTo(). */
  async load(
    loader: BookLoader,
    {
      crawl = true,
      sectionWeights = null,
    }: {
      crawl?: boolean;
      /** The library's text size of each section: the book's writing
       *  mode is the one its heaviest section is written in. */
      sectionWeights?: readonly number[] | null;
    } = {},
  ): Promise<Book> {
    // The parser reads through the prefetcher: bytes it warmed for the
    // sections ahead are answered from memory when the paginator turns
    // into them.
    this.#prefetch?.destroy();
    // The ghost belongs to the book it was made for; so does the strip.
    this.#dropSlide();
    this.#dropStrip();
    const prefetch = new ImagePrefetcher(loader, { crawl });
    this.#prefetch = prefetch;
    prefetch.onavailable = () => {
      // (A chapter the strip was waiting for may be the one.)
      this.strip?.poke();
      this.#handlers.onavailable?.();
    };
    this.#abandonWait();
    this.#failed = null;
    this.#prefetchIndex = -1;
    // sha1 undefined = foliate's WebCrypto default (font deobfuscation keys)
    const book = (await new EPUB({
      ...prefetch.loader,
      sha1: undefined,
    }).init()) as unknown as Book;
    const { transformTarget } = book as { transformTarget?: EventTarget };
    // No script in the book runs, and it fetches nothing from other
    // sites (see inert.ts).
    keepInert(transformTarget);
    // Its viewport units mean the page (see page-units.ts).
    measureByPage(transformTarget);
    // Every CFI the book resolves — for the paginator, the highlight
    // layer, the anchor check — reads the section with the upright-number
    // wrappers transparent (see tcy.ts); on a document without wrappers
    // the filter changes nothing.
    const resolveCFI = (
      book.resolveCFI as (cfi: string, filter?: unknown) => NavTarget
    ).bind(book);
    book.resolveCFI = (cfi: string) => {
      const target = resolveCFI(cfi, tcyFilter);
      const { anchor } = target;
      if (typeof anchor !== "function") return target;
      return {
        ...target,
        anchor: (doc) => {
          const result = anchor(doc);
          // Cross-realm: the section's Range class is not this window's.
          return result && typeof result === "object" && "collapsed" in result
            ? forwardStart(result as Range)
            : result;
        },
      };
    };
    shareSections(book.sections);
    this.book = book;
    prefetch.open(book.sections);
    this.#language = languageInfo(book.metadata?.language);
    this.#inferredLeftward = false;
    this.#nativeVertical = false;
    this.#resolvedMode = null;
    // Before anything renders: the first section is laid out in it.
    if (book.rendition?.layout !== "pre-paginated")
      await this.#resolveWritingMode(prefetch.loader, sectionWeights);
    if (this.book !== book) return book; // destroyed or reopened meanwhile
    // Whether a forced writing mode applies depends on the book's layout.
    this.paginator.setStyles(this.#composedStyles());
    this.paginator.open(book);
    // (Nothing of this book is on screen yet: no place to land on.)
    this.#applyPageTurn(false);
    return book;
  }

  /**
   * Settle the one writing mode the book is laid out in when the reader
   * asks for none, before anything renders. A book read one section at a
   * time in its own sections' modes flips at every horizontal plate, and
   * the strip ran the way the chapter it opened on was written.
   *
   * Only for a book that offers the choice: Chinese, Japanese or Korean
   * by its language, or one whose text is found running vertically (the
   * sniff below; a mislabelled language is common). Any other book keeps
   * its own styles. The book is written the way most of it is: the mode
   * is its heaviest linear section's, read from that section's own
   * styles — a horizontal book's vertical colophon sheet in the manifest
   * says nothing of the book. Without the library's section sizes, the
   * sniff decides, and a CJK book whose spine runs rtl is vertical.
   * A stored choice still outranks it (forcedWritingMode).
   */
  async #resolveWritingMode(
    loader: BookLoader,
    weights: readonly number[] | null,
  ) {
    const book = this.book;
    if (!book) return;
    const cjk = !!this.#language.isCJK;
    let sniffed: boolean | null = null;
    if (!cjk) {
      // As before: only a book that declares no progression is sniffed.
      if (book.dir === "rtl" || book.dir === "ltr") return;
      sniffed = await this.#sniffVertical(loader);
      if (this.book !== book || !sniffed) return;
      this.#inferredLeftward = true;
      this.#nativeVertical = true;
    }
    const heaviest = heaviestLinear(book.sections, weights);
    let vertical: boolean;
    if (heaviest != null) {
      vertical = await this.#sectionVertical(loader, heaviest);
    } else {
      vertical = sniffed ?? (await this.#sniffVertical(loader));
      if (!vertical && cjk && book.dir === "rtl") vertical = true;
    }
    if (this.book !== book) return;
    if (vertical) this.#nativeVertical = true;
    this.#resolvedMode = vertical ? "vertical" : "horizontal";
  }

  /** Look for vertical text the old way: the manifest's stylesheets and
   *  the first linear section's markup (inline styles).
   *
   *  Only a rule that reaches the body counts, the way the paginator's
   *  own check reads the body's computed style: publishers' boilerplate
   *  sheets carry `body.vrtl { writing-mode: vertical-rl }` in every
   *  book, horizontal ones included, gated on a class the body may never
   *  wear. */
  async #sniffVertical(loader: BookLoader): Promise<boolean> {
    const book = this.book;
    if (!book) return false;
    const first = book.sections[this.firstLinearIndex()];
    const sheets = (book.resources?.manifest ?? []).filter(
      (item) => item.mediaType === "text/css",
    );
    const [markup, ...css] = await Promise.all([
      loadQuiet(loader, first?.id),
      ...sheets.map((item) => loadQuiet(loader, item.href)),
    ]);
    const rootClasses = classesOfRoot(markup ?? "");
    const texts: string[] = [];
    if (markup) {
      texts.push(...inlineRootStyles(markup));
      texts.push(...styleBlocks(markup));
    }
    for (const text of css) if (text) texts.push(text);
    return texts.some((text) => verticalBodyRule(text, rootClasses));
  }

  /** Whether the section's own styles set it vertical — its body, or
   *  the elements most of its text is in: its inline root styles, its
   *  <style> blocks and the sheets it links, with what those import one
   *  level down (publishers put the writing mode behind an @import). A
   *  section that cannot be loaded is not. */
  async #sectionVertical(loader: BookLoader, index: number): Promise<boolean> {
    const section = this.book?.sections[index];
    const markup = await loadQuiet(loader, section?.id);
    if (!section || !markup) return false;
    const rootClasses = classesOfRoot(markup);
    const blocks = styleBlocks(markup);
    const texts = [...inlineRootStyles(markup), ...blocks];
    const resolve = (href: string) =>
      section.resolveHref ? section.resolveHref(href) : href;
    const sheets = linkedSheets(markup).map(resolve);
    const linked = await Promise.all(
      sheets.map((href) => loadQuiet(loader, href)),
    );
    const imported = await Promise.all([
      ...blocks.flatMap((css) =>
        importsOf(css).map((href) => loadQuiet(loader, resolve(href))),
      ),
      ...linked.flatMap((css, i) =>
        importsOf(css ?? "").map((href) =>
          loadQuiet(loader, resolvePath(href, sheets[i])),
        ),
      ),
    ]);
    for (const css of [...linked, ...imported]) if (css) texts.push(css);
    return (
      texts.some((text) => verticalBodyRule(text, rootClasses)) ||
      mostTextVertical(markup, texts)
    );
  }

  /** load() then show `target`, falling back to the first linear section
   *  when the target does not resolve. */
  async open(loader: BookLoader, target?: NavInput | null): Promise<Book> {
    const book = await this.load(loader);
    const resolved = target != null ? this.resolve(target) : null;
    this.#cancelTurn();
    const to = resolved ?? { index: this.firstLinearIndex() };
    await this.#reach(to, 0, () => this.#show(to));
    return book;
  }

  firstLinearIndex(): number {
    const i = this.book?.sections.findIndex((s) => s.linear !== "no") ?? 0;
    return i < 0 ? 0 : i;
  }

  lastLinearIndex(): number {
    const sections = this.book?.sections ?? [];
    for (let i = sections.length - 1; i >= 0; i--) {
      if (sections[i].linear !== "no") return i;
    }
    return Math.max(0, sections.length - 1);
  }

  /** null when the target names nothing in this book (unknown section,
   *  href, or a CFI whose spine step no longer matches). */
  resolve(target: NavInput): NavTarget | null {
    const book = this.book;
    if (!book) return null;
    let resolved: NavTarget | null;
    if (typeof target === "number") resolved = { index: target };
    else if (typeof target === "object") {
      resolved = { index: target.index, anchor: target.fraction ?? 0 };
    } else if (CFI.isCFI.test(target)) {
      try {
        resolved = book.resolveCFI(normalizeCFI(target));
      } catch {
        resolved = null;
      }
    } else resolved = book.resolveHref(target);
    if (!resolved) return null;
    const { index } = resolved;
    if (!Number.isInteger(index) || index < 0 || index >= book.sections.length)
      return null;
    return resolved;
  }

  /** Rejects when the target resolves to a section but not to a place in
   *  it (a CFI whose in-document path no longer exists) — and, with a
   *  SectionLoadError, when its section could not be loaded or another
   *  destination was chosen first. The reader is then where it was. */
  async goTo(target: NavInput): Promise<NavTarget | null> {
    const resolved = this.resolve(target);
    if (!resolved) return null;
    await this.#jump(resolved);
    return resolved;
  }

  /** Ask again for the destination that last failed to load. */
  async retry(): Promise<NavTarget | null> {
    // On the scroll strip a chapter that failed at an end is not a place
    // to go to: the reader is where they were, at the seam, and asking
    // again is bringing that chapter onto the strip.
    const seam = this.#seam;
    if (seam && this.strip) {
      if (await this.strip.retry(seam.dir)) return { index: seam.index };
      // (Joined meanwhile, or the strip has gone elsewhere: no failure.)
      if (this.#seam !== seam) return null;
      this.#handlers.onloadfail?.({ index: seam.index });
      throw new SectionLoadError(seam.index);
    }
    const target = this.#failed;
    if (!target) return null;
    await this.#jump(target);
    return target;
  }

  async #jump(target: NavTarget) {
    // The latest destination is the one the reader wants.
    this.#abandonWait();
    this.#failed = null;
    this.#seam = null;
    await this.#reach(target, 0, async () => {
      this.#cancelTurn();
      await this.#show(withTextStart(target));
    });
  }

  /** Hand a destination whose section has loaded to the renderer in
   *  force. */
  #show(target: NavTarget, reason = "navigation"): Promise<void> {
    return this.strip
      ? this.strip.goTo(target, reason)
      : this.paginator.goTo(target);
  }

  /** Whether section `index` can be shown without the network: its
   *  document is in memory (read, prefetched, or loaded for a ghost).
   *  Never a probe. */
  sectionAvailable(index: number): boolean {
    const section = this.book?.sections[index];
    return !!section && !!this.#prefetch?.available(section.id);
  }

  /** Where the slow fetch of the rest of the book's text stands (a debug
   *  handle; see prefetch.ts). */
  get crawl(): ImagePrefetcher["crawl"] | null {
    return this.#prefetch?.crawl ?? null;
  }

  /**
   * Every move into another section comes through here, and the section
   * is loaded BEFORE the paginator hears of the move: a load that has
   * not succeeded changes nothing. Until it has, the paginator, the
   * slide's ghosts, `lastLocation` and everything reported from them
   * stay on the page the reader came from; if it fails, or the reader
   * turns away first, that is still where they are.
   *
   * The wait shows as follows. A jump (dir 0) leaves the page on screen
   * as it is — there is nothing to return to if it fails. A faded turn
   * fades the page out to the bare paper and back in on whatever comes:
   * the next chapter, or the same page again. (The slide has its own
   * sheet of bare paper — slide.ts.) `onpending` lets the integration
   * layer show that something is on its way when the wait gets long.
   */
  async #reach(
    target: NavTarget,
    dir: 1 | -1 | 0,
    proceed: () => Promise<void>,
  ): Promise<void> {
    const book = this.book;
    const { index } = target;
    const section = book?.sections[index];
    if (!section || index === this.currentIndex()) return proceed();
    const id = ++this.#nav;
    this.#waiting = { dir };
    if (dir && this.effectivePageTurn() === "fade" && !prefersReducedMotion()) {
      this.#fade(0, FADE_OUT_MS);
      this.#awaitingPage = true;
    }
    this.#handlers.onpending?.(true);
    try {
      await section.load();
    } catch (e) {
      if (id !== this.#nav) throw new SectionLoadError(index, true);
      console.warn(e);
      this.#endWait();
      // (Nothing on screen yet: the book could not be opened, which is
      // the caller's to say.)
      if (this.lastLocation) {
        this.#failed = target;
        this.#handlers.onloadfail?.({ index });
      }
      throw new SectionLoadError(index);
    }
    if (id !== this.#nav || this.book !== book) {
      section.unload();
      throw new SectionLoadError(index, true);
    }
    try {
      // The paginator's own load of the section is this one, landed.
      await proceed();
    } finally {
      section.unload();
      if (id === this.#nav) this.#endWait();
    }
  }

  #endWait() {
    if (!this.#waiting) return;
    this.#waiting = null;
    this.#showPage();
    this.#handlers.onpending?.(false);
  }

  /** Give up the destination being waited for: the page is the reader's
   *  again, as it was. */
  #abandonWait() {
    if (!this.#waiting) return;
    this.#nav++;
    this.#endWait();
  }

  /** The section a turn from the page the live paginator is on leads
   *  into; null while the turn stays inside the section, or at either
   *  end of the book. */
  #crossing(dir: 1 | -1): number | null {
    const sections = this.book?.sections;
    const from = this.currentIndex();
    if (!sections || from == null) return null;
    try {
      const { page, pages } = this.paginator;
      if (dir > 0 ? page < pages - 2 : page > 1) return null;
    } catch {
      return null; // nothing rendered yet
    }
    for (let i = from + dir; i >= 0 && i < sections.length; i += dir)
      if (sections[i].linear !== "no") return i;
    return null;
  }

  /** A turn into section `index`, once that has loaded. A section that
   *  does not load leaves the page where it is (onloadfail has said so). */
  #reachTurn(index: number, dir: 1 | -1): Promise<void> {
    return this.#reach({ index, anchor: dir > 0 ? 0 : 1 }, dir, () =>
      this.#paginatorTurn(dir),
    ).catch((e) => {
      if (!isSectionLoadError(e)) throw e;
    });
  }

  /** A turn with no animation of its own. */
  #bareTurn(dir: 1 | -1): Promise<void> {
    const into = this.#crossing(dir);
    return into == null ? this.#paginatorTurn(dir) : this.#reachTurn(into, dir);
  }

  prev() {
    return this.#turn(-1);
  }

  next() {
    return this.#turn(1);
  }

  /**
   * One page back or forward. Only page turns come through here:
   * navigation (goTo, a writing-mode reload) never animates and abandons
   * a turn in progress.
   *
   * In the slide mode the turn is the cover slide (slide.ts); a turn
   * whose page is in a section that has not loaded yet still slides,
   * over a sheet of bare paper. A reader who asked for reduced motion,
   * and a turn that goes nowhere (first or last page), get the bare
   * paginator.
   *
   * While a destination is being waited for, a turn is how the reader
   * gives it up: the turn back from a pending turn, any turn from a
   * pending jump (which is then made, from the page still on screen).
   * The same turn again is already on its way.
   */
  #turn(dir: 1 | -1): Promise<void> {
    if (this.#waiting) {
      const waited = this.#waiting.dir;
      if (waited === dir) return Promise.resolve();
      this.#abandonWait();
      if (waited !== 0) return Promise.resolve();
    }
    // The strip has no pages: a turn is a screen's move along it.
    if (this.strip) {
      this.strip.page(dir);
      return Promise.resolve();
    }
    const mode = this.effectivePageTurn();
    const slide =
      (mode === "slide" || mode === "curl") && !prefersReducedMotion()
        ? this.#slide
        : null;
    // A slide under way takes the turn itself (it ends early and this
    // one follows), whatever the page still on screen says about edges.
    if (slide?.busy) {
      slide.turn(dir);
      return Promise.resolve();
    }
    if (mode === "instant" || prefersReducedMotion() || this.#atEdge(dir)) {
      if (this.#slide?.covering)
        return this.#landLive().then(() => this.#bareTurn(dir));
      this.#cancelTurn();
      return this.#bareTurn(dir);
    }
    // A fade already on its way (a turn the slide could not show): two
    // kinds of turn must not overlap, and a turn must not be lost
    // either. The latest one asked for is made when the fade is over.
    if (slide && this.#fading()) {
      this.#afterFade = dir;
      return Promise.resolve();
    }
    if (slide?.turn(dir)) return Promise.resolve();
    return this.#fadeTurn(dir);
  }

  /** A faded turn is somewhere between its fade-out and its page. */
  #fading(): boolean {
    return this.#fadeTimer != null || this.#turning || this.#awaitingPage;
  }

  /**
   * The faded turn: the page fades out, the paginator jumps, and the new
   * page fades in once it is on screen (the relocation says so — across
   * a chapter boundary that is after the load).
   *
   * Paging quickly must feel as it does without the fade. The paginator
   * drops turns for 100ms after one; the fade-out pushes that window
   * back by its own length, so a turn asked for a full lock after the
   * previous one, yet before the paginator is free again, is kept and
   * made the moment it is — at most one, never a backlog. (A turn asked
   * for while a chapter is still loading is dropped, as it always was.)
   */
  #fadeTurn(dir: 1 | -1): Promise<void> {
    const now = performance.now();
    // Fading out: the previous turn is under 40ms old.
    if (this.#fadeTimer != null) return Promise.resolve();
    if (this.#turning) {
      if (
        now - this.#turnStartedAt < TURN_LOCK_SLACK_MS &&
        now - this.#turnAskedAt >= TURN_LOCK_MS
      ) {
        this.#queuedTurn = dir;
        this.#turnAskedAt = now;
      }
      return Promise.resolve();
    }
    // Into another section: that is loaded first, behind the faded page.
    const into = this.#crossing(dir);
    if (into != null) return this.#reachTurn(into, dir);
    this.#turnAskedAt = now;
    this.#fade(0, FADE_OUT_MS);
    this.#fadeTimer = setTimeout(() => {
      this.#fadeTimer = null;
      this.#fadedTurn(dir);
    }, FADE_OUT_MS);
    return Promise.resolve();
  }

  #paginatorTurn(dir: 1 | -1): Promise<void> {
    return dir < 0 ? this.paginator.prev() : this.paginator.next();
  }

  /** Nothing to turn to: no fade for a turn that goes nowhere. */
  #atEdge(dir: 1 | -1): boolean {
    try {
      return dir < 0 ? this.paginator.atStart : this.paginator.atEnd;
    } catch {
      return false; // nothing rendered yet
    }
  }

  #fadedTurn(dir: 1 | -1) {
    const generation = this.#fadeGeneration;
    this.#turning = true;
    this.#turnStartedAt = performance.now();
    this.#awaitingPage = true;
    const done = () => {
      if (generation !== this.#fadeGeneration) return;
      this.#turning = false;
      // The paginator refused the turn (nothing relocated): the page
      // that faded out comes back.
      this.#showPage();
      const queued = this.#queuedTurn;
      this.#queuedTurn = null;
      if (queued) {
        const into = this.#crossing(queued);
        if (into != null) void this.#reachTurn(into, queued);
        else this.#fadedTurn(queued);
        return;
      }
      const kept = this.#afterFade;
      this.#afterFade = null;
      if (kept) void this.#turn(kept);
    };
    this.#paginatorTurn(dir).then(done, done);
  }

  #showPage() {
    if (!this.#awaitingPage) return;
    this.#awaitingPage = false;
    this.#fade(1, FADE_IN_MS);
  }

  #fade(to: 0 | 1, ms: number) {
    const el = this.paginator;
    if (typeof el.animate !== "function") return;
    this.#fadeAnimation?.cancel();
    // What lies under a fading page is the reader's background, not the
    // slide's other sheet.
    if (to === 0) this.#slide?.conceal();
    const animation = el.animate([{ opacity: to ? 0 : 1 }, { opacity: to }], {
      duration: ms,
      easing: "ease-out",
      fill: "forwards",
    });
    this.#fadeAnimation = animation;
    if (to === 0) return;
    // Faded in: drop the animation, the element's own opacity is 1.
    animation.onfinish = () => {
      animation.cancel();
      if (this.#fadeAnimation === animation) this.#fadeAnimation = null;
      this.#slide?.reveal();
    };
  }

  /** Drop a fade in progress — and the turn behind it, if it has not
   *  reached the paginator yet. The page is fully visible afterwards. */
  #cancelFade() {
    this.#fadeGeneration++;
    if (this.#fadeTimer != null) clearTimeout(this.#fadeTimer);
    this.#fadeTimer = null;
    this.#fadeAnimation?.cancel();
    this.#fadeAnimation = null;
    this.#awaitingPage = false;
    this.#turning = false;
    this.#queuedTurn = null;
    this.#afterFade = null;
    this.#slide?.reveal();
  }

  /** Abandon a page turn in progress, faded or sliding. */
  #cancelTurn() {
    this.#cancelFade();
    this.#slide?.cancel();
  }

  /**
   * Whether the book advances leftward — the physical→reading direction
   * every gesture and arrow maps through. The book's declared page
   * progression rules for all of it (a vertical-rl novel's horizontal
   * illustration page still turns leftward; the epub.js reader and
   * upstream foliate do the same). A book that declares nothing gets one
   * book-level inference for the session (see #inferredLeftward) — never
   * a per-section reading, which flips at every plate.
   */
  advancesLeftward(): boolean {
    // A forced writing mode — asked for, or settled for a CJK book at
    // load — outranks the book's declared progression:
    // vertical-rl columns run right to left, horizontal CJK left to right
    // — also in a book whose spine says rtl because it was set vertically.
    const forced = this.forcedWritingMode();
    if (forced) return forced === "vertical";
    const dir = this.book?.dir;
    if (dir === "rtl") return true;
    if (dir === "ltr") return false;
    return this.#inferredLeftward;
  }

  /** Whether what lies to the left on screen is what comes next: a strip
   *  that runs leftward goes on there, whatever the book declares. */
  leftIsNext(): boolean {
    return this.strip?.vertical || this.advancesLeftward();
  }

  /** Whether the section on screen is laid out to advance leftward
   *  (vertical writing, or rtl columns). */
  sectionAdvancesLeftward(): boolean {
    return this.vertical || this.sectionRtl;
  }

  goLeft() {
    return this.advancesLeftward() ? this.next() : this.prev();
  }

  goRight() {
    return this.advancesLeftward() ? this.prev() : this.next();
  }

  setPageTurn(mode: PageTurnMode) {
    if (mode !== this.pageTurn) void this.#landLive();
    this.pageTurn = mode;
    this.#applyPageTurn();
  }

  /** The page-turn mode in force. The slide moves whole pages over one
   *  another, so it applies to every section alike — vertical text and a
   *  section laid out against the book's direction included. */
  effectivePageTurn(): PageTurnMode {
    return this.pageTurn;
  }

  /** Build the slide's further renderings when the mode asks for them,
   *  and take them down when it does not: the other modes pay nothing. */
  #applyPageTurn(land = true) {
    const book = this.book;
    const reflowable = !!book && book.rendition?.layout !== "pre-paginated";
    this.#applyStrip(this.pageTurn === "scroll" && reflowable, land);
    const style =
      this.pageTurn === "slide" || this.pageTurn === "curl"
        ? this.pageTurn
        : null;
    const wanted = !!style && reflowable;
    // The slide and the curl draw their sheets differently: one is not
    // turned into the other, it is built anew (its ghosts with it).
    if (!wanted || !book || (this.#slide && this.#slide.style !== style)) {
      this.#dropSlide();
      if (!wanted || !book) return;
    }
    if (this.#slide) return;
    // The slide ends a turn itself; the paginator's 100ms pause after
    // each one would drop the turn that follows a skipped slide.
    this.paginator.setAttribute("no-turn-lock", "");
    const slide = new CoverSlide(
      {
        container: this.#container,
        live: this.paginator,
        book,
        styles: () => this.#composedStyles(),
        directionOf: this.directionOf,
        leftward: () => this.advancesLeftward(),
        reducedMotion: prefersReducedMotion,
        turnLive: (dir) => this.#paginatorTurn(dir),
        request: (dir) => void this.#turn(dir),
        fallback: (dir) => void this.#fadeTurn(dir),
        pending: (waiting) => this.#handlers.onpending?.(waiting),
        failed: (index, dir) => {
          this.#failed = { index, anchor: dir > 0 ? 0 : 1 };
          this.#handlers.onloadfail?.({ index });
        },
        visible: () => this.#liveLocation?.range ?? null,
        onload: (detail) => this.#onGhostLoad(detail),
        onoverlayer: ({ doc, index, attach }, ghost) => {
          const overlayer = new Overlayer();
          attach(overlayer);
          this.#handlers.onghostoverlayer?.({ doc, index, overlayer }, ghost);
        },
        ongone: (ghost) => this.#handlers.onghostoverlayer?.(null, ghost),
        shown: (detail, turned) => this.#onShown(detail, turned),
        uncovered: () => this.#onUncovered(),
      },
      style!,
    );
    slide.setBackground(this.#pageColor);
    this.#slide = slide;
    // Already reading: a ghost goes to the neighbour of this page.
    if (this.lastLocation) slide.sync();
  }

  /** Whether the book is shown as one scrolled strip of chapters. */
  get scrolled(): boolean {
    return !!this.strip;
  }

  /** The end of the book is on screen. */
  atEnd(): boolean {
    if (this.strip) return this.strip.atEnd;
    try {
      return this.paginator.atEnd;
    } catch {
      return false; // nothing rendered yet
    }
  }

  /** Put the strip in the paginator's place, or the paginator back in
   *  its own, at the place the reader is. */
  #applyStrip(wanted: boolean, land: boolean) {
    const book = this.book;
    if (wanted === !!this.strip || (wanted && !book)) return;
    const at = land ? this.lastLocation : null;
    const target = at ? this.resolve(at.startCfi) : null;
    this.#abandonWait();
    this.#cancelTurn();
    if (wanted && book) {
      this.paginator.style.display = "none";
      this.#stripLook = this.#lookOfStrip();
      this.strip = new ScrollStrip({
        container: this.#container,
        book,
        styles: () => this.#composedStyles(),
        layout: () => this.#stripLayout,
        directionOf: this.directionOf,
        background: this.#pageColor,
        reducedMotion: prefersReducedMotion,
        // (Every chapter is set the strip's way, whichever its own is.)
        onload: ({ doc, index, vertical }) =>
          this.#onSection(doc, index, vertical),
        onrelocate: (detail) => this.#onStripRelocate(detail),
        onoverlayer: ({ doc, index, attach }) => {
          const overlayer = new Overlayer();
          attach(overlayer);
          this.#handlers.onoverlayer?.({ doc, index, overlayer });
        },
        ongone: (detail) => this.#handlers.onsectiongone?.(detail),
        onfail: (seam) => {
          this.#failed = null;
          this.#seam = seam;
          this.#handlers.onloadfail?.({ index: seam.index });
        },
        onrecover: ({ dir }) => {
          if (this.#seam?.dir !== dir) return;
          this.#seam = null;
          this.#handlers.onloadrecover?.();
        },
        online: () => globalThis.navigator?.onLine !== false,
        onreflow: () => this.#handlers.onreflow?.(),
      });
      if (target) this.#land(target, (to) => this.#show(to, "anchor"));
      return;
    }
    this.#dropStrip();
    if (!target) return;
    // The paginator may hold this very section from before the strip
    // took over, laid out for a screen and styles that are no longer:
    // it is loaded again rather than scrolled.
    const held = this.paginator.getContents()[0]?.index;
    const styles = this.#composedStyles();
    this.paginator.setStyles(styles);
    this.#land(target, (to) =>
      held === to.index
        ? this.paginator.reload(to.anchor ?? 0, styles)
        : this.paginator.goTo(to),
    );
  }

  /** A change of renderer lands on the place the reader was. */
  #land(target: NavTarget, show: (to: NavTarget) => Promise<void>) {
    this.#reach(target, 0, () => show(withTextStart(target))).catch((e) => {
      if (!isSectionLoadError(e)) console.error(e);
    });
  }

  #dropStrip() {
    if (this.#stripLookTimer) clearTimeout(this.#stripLookTimer);
    this.#stripLookTimer = null;
    const strip = this.strip;
    if (!strip) return;
    this.strip = null;
    this.#seam = null;
    strip.destroy();
    this.paginator.style.display = "";
  }

  /** The strip's margins and longest lines (the paginator's own layout
   *  is declared through setLayout). */
  setStripLayout(layout: StripLayout) {
    this.#stripLayout = layout;
    this.#restyleStrip();
  }

  #lookOfStrip(): string {
    return JSON.stringify([this.#composedStyles(), this.#stripLayout]);
  }

  /** New styles or a new layout under a strip that is being read are
   *  taken in place (strip.restyle) — once for however many settings
   *  changed together. (A change of the writing direction is not one of
   *  them: see setWritingMode.) */
  #restyleStrip() {
    if (!this.strip) return;
    if (this.#stripLookTimer) clearTimeout(this.#stripLookTimer);
    this.#stripLookTimer = setTimeout(() => {
      this.#stripLookTimer = null;
      const strip = this.strip;
      const look = this.#lookOfStrip();
      if (!strip || look === this.#stripLook) return;
      this.#stripLook = look;
      strip.restyle();
    }, 0);
  }

  #dropSlide() {
    const slide = this.#slide;
    if (!slide) return;
    this.#slide = null;
    slide.destroy();
    this.paginator.removeAttribute("no-turn-lock");
    this.#handlers.onghostoverlayer?.(null);
  }

  /** One of the slide's ghost paginators, when there is any — the one
   *  in the turn under way, else the one on the page ahead. For probes
   *  and tests, like the handles after it; nothing in the reader reads
   *  positions from a ghost. */
  get ghost(): PaginatorElement | null {
    return this.#slide?.ghost ?? null;
  }

  /** The section and visible text that ghost last settled on. */
  get ghostLocation(): { index: number; range: Range | null } | null {
    return this.#slide?.shown ?? null;
  }

  /** The ghost lying over the live paginator, while that is still
   *  making the turn the reader has already seen (null otherwise). */
  get cover(): PaginatorElement | null {
    return this.#slide?.cover ?? null;
  }

  /** Resolves once the page on screen is the live paginator's own: at
   *  once as a rule, after its catch-up when a slide has just landed. */
  settle(): Promise<void> {
    return this.#slide?.flush() ?? Promise.resolve();
  }

  /** Every ghost there is: one in the middle of a chapter, more near a
   *  chapter boundary. */
  get ghosts(): PaginatorElement[] {
    return this.#slide?.ghosts ?? [];
  }

  /** The ghost holding the page one turn back (−1) or forward (1). */
  ghostFor(dir: 1 | -1): PaginatorElement | null {
    return this.#slide?.ghostFor(dir) ?? null;
  }

  /** The curl's fold on screen (see CoverSlide.fold), for probes. */
  get curlFold() {
    return this.#slide?.fold ?? null;
  }

  /** The back of the curled sheet: the page it is on, and whether it
   *  shows (see CoverSlide.back). */
  get curlBack() {
    return this.#slide?.back ?? null;
  }

  /** What became of the slide's last turns, and the sections loaded
   *  into its ghosts. */
  get slideLog(): SlideEvent[] {
    return this.#slide?.log ?? [];
  }

  /** The page's own colour. In the slide mode it backs both renderings,
   *  so a sheet hides the one under it whatever the book's CSS leaves
   *  transparent. */
  setPageColor(color: string) {
    this.#pageColor = color;
    // What shows while a page has faded out and its chapter is on its
    // way: the bare paper, not the reader's backdrop.
    this.#container.style.background = color;
    this.#slide?.setBackground(color);
    this.strip?.setBackground(color);
  }

  /** The slide (or the curl) following the finger: the gesture layer
   *  reports each move (previous − current, px along the screen's axes)
   *  and, for the curl, which corner to hold the sheet by, where the
   *  finger is (in the reader's container)… */
  dragBy(
    dx: number,
    dy = 0,
    at: { x: number; y: number } | null = null,
  ): boolean {
    const mode = this.effectivePageTurn();
    if (mode !== "slide" && mode !== "curl") return false;
    // (While a fallback fade has the page the finger is only kept track
    // of: a sheet joins it once the fade is over.)
    return this.#slide?.dragBy(dx, this.#fading(), dy, at) ?? false;
  }

  /** …and the release, with its velocity (px/ms). False when the slide
   *  did not have the gesture, had no page to pull toward, or a fade was
   *  in its way: it is a plain threshold swipe then. */
  dragEnd(vx: number): boolean {
    return this.#slide?.dragEnd(vx) ?? false;
  }

  /** The touch was cancelled, or another began. */
  dragCancel() {
    this.#slide?.dragCancel();
  }

  /** CSS injected into every section. A pair is [before, after]: `before`
   *  is prepended to <head> (the book's own styles win), `after` appended
   *  (ours win at equal specificity). The forced writing mode, when there
   *  is one, rides at the end of `after`. */
  setStyles(styles: string | [string, string]) {
    this.#styles = styles;
    const composed = this.#composedStyles();
    this.paginator.setStyles(composed);
    this.#slide?.setStyles(composed);
    this.#restyleStrip();
  }

  #composedStyles(): string | [string, string] {
    const forced = this.forcedWritingMode();
    const [before, after] = Array.isArray(this.#styles)
      ? this.#styles
      : ["", this.#styles];
    return [
      before,
      after + PLATE_CSS + LEAD_CSS + (forced ? writingModeCss(forced) : ""),
    ];
  }

  /** The writing mode in force: the one asked for, else the one settled
   *  for the book at load (#resolveWritingMode). Null when the book's own
   *  stands: a book that offers no choice left on Auto, or a fixed-layout
   *  book, whose pages are drawn rather than set. */
  forcedWritingMode(): Exclude<WritingMode, "auto"> | null {
    if (this.book?.rendition?.layout === "pre-paginated") return null;
    if (this.writingMode !== "auto") return this.writingMode;
    return this.#resolvedMode;
  }

  /** Whether choosing a writing direction makes sense for this book: a
   *  Chinese, Japanese or Korean one by its declared language, or one
   *  whose own text runs vertically (a mislabelled language is common). */
  offersWritingMode(): boolean {
    if (this.book?.rendition?.layout === "pre-paginated") return false;
    return !!this.#language.isCJK || this.#nativeVertical;
  }

  /**
   * Force the book horizontal or vertical, or hand it back to its own
   * styles ("auto"). The paginator reads a section's writing mode once,
   * when it loads it, so the section on screen is loaded again — at
   * `anchor` (a CFI; the start of the visible text when omitted), which
   * the new layout re-derives its page from. Resolves to whether a
   * section was laid out again; before the first render the mode is only
   * recorded.
   */
  async setWritingMode(mode: WritingMode, anchor?: string): Promise<boolean> {
    if (mode === this.writingMode) return false;
    // The section laid out again is the one the reader is on: the live
    // paginator first makes whatever turn it still owes a slide.
    if (this.#slide?.covering) {
      await this.settle();
      if (mode === this.writingMode) return false;
    }
    const before = this.forcedWritingMode();
    this.writingMode = mode;
    const index = this.currentIndex();
    if (index == null) {
      this.paginator.setStyles(this.#composedStyles());
      return false;
    }
    if (this.forcedWritingMode() === before) return false;
    const cfi = anchor || this.lastLocation?.startCfi;
    const target = cfi ? this.resolve(cfi) : null;
    this.#abandonWait();
    this.#cancelTurn();
    if (this.strip) {
      // The strip runs the way the chapter it is opened on is written:
      // it is built anew at the anchor.
      this.#stripLook = this.#lookOfStrip();
      await this.strip.open(
        target
          ? withTextStart(target)
          : { index, anchor: this.lastLocation?.fraction ?? 0 },
        "anchor",
      );
      return true;
    }
    // The ghosts read their sections' writing mode at load too: fresh
    // ones follow the page the reload lands on.
    this.#slide?.reset();
    await this.paginator.reload(
      target?.index === index && target.anchor != null
        ? withTextStart(target).anchor
        : (this.lastLocation?.fraction ?? 0),
      this.#composedStyles(),
    );
    return true;
  }

  /** Declare layout parameters. Only changed values are written, so a
   *  re-declaration of the same layout triggers no re-render. */
  setLayout(params: LayoutParams) {
    this.#writeLayout(this.paginator, params);
  }

  /** The same declaration for the slide's ghosts. A ghost's section may
   *  be written the other way from the one on screen (a horizontal plate
   *  in a vertical book), so each gets the layout for its own section's
   *  writing mode — see `onghostload`. */
  setGhostLayout(layoutFor: (vertical: boolean) => LayoutParams) {
    // (The back of a curled sheet too: it shows a page as laid out.)
    // One still on its way to a section gets the layout on screen.
    for (const ghost of this.#slide?.renderings ?? []) {
      const doc = ghost.getContents()[0]?.doc;
      const direction = doc && this.#directions.get(doc);
      this.#writeLayout(ghost, layoutFor((direction ?? this).vertical));
    }
  }

  #writeLayout(paginator: PaginatorElement, params: LayoutParams) {
    for (const key of Object.keys(params) as (keyof LayoutParams)[]) {
      const value = params[key];
      if (value == null) continue;
      const attr = ATTR_FOR[key];
      const next = attrValue(key, value);
      if (paginator.getAttribute(attr) !== next) {
        paginator.setAttribute(attr, next);
      }
    }
  }

  /** The point CFI at the start of a range CFI (a point CFI is returned
   *  as-is). */
  collapseCFI(cfi: string): string {
    try {
      return CFI.collapse(normalizeCFI(cfi));
    } catch {
      return cfi;
    }
  }

  cfiOf(index: number, range: Range | null): string {
    const base = this.book?.sections[index]?.cfi ?? CFI.fake.fromIndex(index);
    if (!range) return base;
    return CFI.joinIndir(base, cfiFromRange(range));
  }

  /** The reading position a range stands for: the point CFI of where its
   *  text starts (see textStart) — what a relocation reports as
   *  `startCfi` and progress saves store. */
  positionCFI(index: number, range: Range): string {
    return this.cfiOf(index, textStart(range));
  }

  currentCFI(): string | null {
    return this.lastLocation?.cfi ?? null;
  }

  /** Index of the section on screen (null before the first render). */
  currentIndex(): number | null {
    if (this.strip) return this.strip.pinnedIndex;
    return this.paginator.getContents()[0]?.index ?? null;
  }

  /** The rendered sections, the one being read first: one of them in
   *  the paged modes, every chapter mounted on the strip in "scroll". */
  getContents(): ReturnType<PaginatorElement["getContents"]> {
    if (!this.strip) return this.paginator.getContents();
    return this.strip.getContents().map(({ index, doc, overlayer }) => ({
      index,
      doc,
      overlayer: (overlayer as OverlayerInstance | null) ?? undefined,
    }));
  }

  /** A section's parsed, unrendered document — the DOM that kosync
   *  xpointers, footnote lookups and anything else structural read,
   *  free of the styles and overlays the rendered copy carries. Parsed
   *  once per section; null when the section fails to load. */
  pristineDocument(index: number): Promise<Document | null> {
    let pending = this.#pristineDocs.get(index);
    if (!pending) {
      const section = this.book?.sections[index];
      pending = (section ? section.createDocument() : Promise.resolve(null))
        .then((doc) => doc ?? null)
        .catch(() => null);
      this.#pristineDocs.set(index, pending);
    }
    return pending;
  }

  /**
   * Search the whole book, one section per step: each yield carries a
   * section's hits (possibly none) so a consumer can show results as they
   * come. Matching is foliate's — case- and diacritic-insensitive,
   * grapheme-granular, in the book's language. Ranges come from a fresh
   * parse of each section (not the pristine cache: a full-book search
   * should not pin every document in memory) and are reported as CFIs,
   * which resolve identically in the rendered copy.
   */
  async *search(
    query: string,
    signal?: AbortSignal,
  ): AsyncGenerator<{ index: number; hits: SearchHit[] }> {
    const book = this.book;
    if (!book) return;
    const matcher = searchMatcher(textWalker, {
      defaultLocale: this.#language.canonical ?? "en",
      matchCase: false,
      matchDiacritics: false,
      matchWholeWords: false,
    });
    for (let index = 0; index < book.sections.length; index++) {
      if (signal?.aborted) return;
      let doc: Document | null = null;
      try {
        doc = await book.sections[index].createDocument();
      } catch {
        doc = null;
      }
      if (!doc?.body) continue;
      const hits: SearchHit[] = [];
      for (const { range, excerpt } of matcher(doc, query)) {
        if (signal?.aborted) return;
        hits.push({
          index,
          cfi: this.cfiOf(index, range),
          excerpt: `${excerpt.pre}${excerpt.match}${excerpt.post}`,
        });
      }
      yield { index, hits };
    }
  }

  destroy() {
    this.#nav++;
    this.#waiting = null;
    this.#cancelFade();
    this.#dropSlide();
    this.#dropStrip();
    try {
      this.paginator.destroy();
    } catch {
      // destroy() before the first section loaded has no view to tear down
    }
    this.paginator.remove();
    this.#pristineDocs.clear();
    this.#prefetch?.destroy();
    this.#prefetch = null;
    this.book?.destroy?.();
    this.book = null;
  }

  /**
   * Which way a rendered section runs (direction.ts): answered once for
   * each document, when it is first asked — the reader's styles are in
   * force by then, and nothing has been laid out — and the same for the
   * paginator, the slide's ghosts, the strip and the integration layer.
   */
  readonly directionOf = (doc: Document): SectionDirection => {
    let direction = this.#directions.get(doc);
    if (!direction) {
      // Where the document names no direction, its book's language does.
      const root = doc.documentElement;
      if (!this.#language.isCJK) root.dir ||= this.#language.direction ?? "";
      const forced = this.forcedWritingMode();
      if (forced) {
        // A `dir` attribute the injected rules cannot outrank; the
        // rendered copy is ours to adjust.
        if (root.dir === "rtl") root.dir = "ltr";
        if (doc.body.dir === "rtl") doc.body.dir = "ltr";
      }
      direction = sectionDirection(doc, forced);
      this.#directions.set(doc, direction);
    }
    return direction;
  };

  /**
   * What every rendered copy of a section gets before it is laid out —
   * the live one and the slide's ghost alike, so the two read the same:
   * the book's language where the document names none, upright numbers,
   * illustration plates. `vertical`: the way it will be laid out.
   */
  #prepareSection(doc: Document, vertical: boolean) {
    doc.documentElement.lang ||= this.#language.canonical ?? "";
    if (this.forcedWritingMode() === "vertical") this.#combineNumbers(doc);
    if (vertical) markPlates(doc);
    markLeads(doc);
    openBoxes(doc);
    keepHangingIndents(doc);
  }

  /** A section is about to be read, laid out `vertical` or not. What it
   *  is by its own styles tells of the book — unless a writing mode is
   *  forced: what that shows says nothing about it. */
  #onSection(doc: Document, index: number, vertical: boolean) {
    const own = this.directionOf(doc);
    this.#prepareSection(doc, vertical);
    this.vertical = vertical;
    this.sectionRtl = own.rtl;
    if (!this.forcedWritingMode()) {
      if (own.vertical || own.rtl) this.#inferredLeftward = true;
      if (own.vertical) this.#nativeVertical = true;
    }
    this.#handleLinks(doc, index);
    this.#handlers.onload?.({ doc, index, vertical });
  }

  #onLoad({ doc, index }: { doc: Document; index: number }) {
    this.#onSection(doc, index, this.directionOf(doc).vertical);
  }

  #onStripRelocate(detail: StripRelocation) {
    this.#report(this.#locate(detail));
  }

  /** A section for one of the slide's ghosts: the same adjustments,
   *  none of the reader's state (the writing mode on screen, the inferred
   *  direction) and none of its listeners. */
  #onGhostLoad({ doc, index }: { doc: Document; index: number }) {
    const { vertical } = this.directionOf(doc);
    this.#prepareSection(doc, vertical);
    this.#handlers.onghostload?.({ doc, index, vertical });
  }

  /**
   * A book forced vertical has its short numbers stood upright (tcy.ts)
   * — only text the force turned. Text the book itself sets vertically
   * (the whole body, or an inner container) comes with the publisher's
   * own markup and is left as written, as is anything the book already
   * combines or sets upright. The section's own writing mode is read
   * with the forced rules standing down for the moment; this runs at
   * load, before the first layout.
   */
  #combineNumbers(doc: Document) {
    const win = doc.defaultView;
    const root = doc.documentElement;
    if (!win) return;
    root.setAttribute(OWN_LAYOUT_ATTR, "");
    try {
      combineShortNumbers(doc, (parent) => {
        const style = win.getComputedStyle(parent);
        const combine =
          style.getPropertyValue("text-combine-upright") ||
          style.getPropertyValue("-webkit-text-combine");
        const orientation = style.getPropertyValue("text-orientation");
        return (
          !style.writingMode.startsWith("vertical") &&
          !style.writingMode.startsWith("sideways") &&
          (!combine || combine === "none") &&
          (!orientation || orientation === "mixed")
        );
      });
    } catch (e) {
      console.error(e);
    } finally {
      root.removeAttribute(OWN_LAYOUT_ATTR);
    }
  }

  #onCreateOverlayer({
    doc,
    index,
    attach,
  }: {
    doc: Document;
    index: number;
    attach: (overlayer: OverlayerInstance) => void;
  }) {
    const overlayer = new Overlayer();
    attach(overlayer);
    this.#handlers.onoverlayer?.({ doc, index, overlayer });
  }

  #handleLinks(doc: Document, index: number) {
    const book = this.book;
    const section = book?.sections[index];
    doc.addEventListener("click", (e) => {
      // Whatever the browser would follow: a link, an area of a picture,
      // a link in an SVG that names its target the old way.
      const a = (e.target as Element | null)?.closest?.("a, area");
      if (!a) return;
      e.preventDefault();
      const raw =
        a.getAttribute("href") ??
        a.getAttributeNS("http://www.w3.org/1999/xlink", "href");
      if (raw === null) return;
      const href = section?.resolveHref?.(raw) ?? raw;
      if (book?.isExternal?.(href)) {
        // (Not `javascript:`, nor an address that opens another app.)
        if (/^(https?|mailto|tel):/i.test(raw.trim()))
          globalThis.open(raw.trim(), "_blank", "noopener");
        return;
      }
      if (
        this.#handlers.onlink?.({
          href,
          index,
          anchor: a as HTMLAnchorElement,
        })
      )
        return;
      this.goTo(href).catch((err) => {
        // (A section that would not load has been reported already.)
        if (!isSectionLoadError(err)) console.error(err);
      });
    });
  }

  #locate(detail: {
    reason: string;
    index: number;
    fraction?: number;
    size?: number;
    range?: Range | null;
  }): Relocation {
    const range = detail.range ?? null;
    const cfi = this.cfiOf(detail.index, range);
    return {
      reason: detail.reason,
      index: detail.index,
      fraction: detail.fraction ?? 0,
      size: detail.size,
      range,
      cfi,
      startCfi: range ? this.positionCFI(detail.index, range) : cfi,
    };
  }

  #onRelocate(detail: {
    reason: string;
    index: number;
    fraction?: number;
    size?: number;
    range?: Range | null;
  }) {
    // (Never a place: what a paginator reports of a section it does not
    // have — or of itself while the strip is what the reader sees.)
    if (!Number.isInteger(detail.index) || detail.index < 0) return;
    if (this.strip) return;
    const location = this.#locate(detail);
    this.#liveLocation = location;
    this.#showPage();
    this.#slide?.relocated();
    // Under one of the slide's ghosts the live paginator is catching up
    // with a page the reader is already on, and has been told of
    // (#onShown): its way there is nobody's news.
    if (this.#slide?.covering) return;
    this.#report(location);
  }

  #report(location: Relocation) {
    this.lastLocation = location;
    if (location.index !== this.#prefetchIndex) {
      this.#prefetchIndex = location.index;
      this.#prefetch?.around(location.index);
    }
    this.#handlers.onrelocate?.(location);
  }

  /** A slide has landed: the reader is on the page a ghost shows, and
   *  everything that follows the reader's place — the chapter named, the
   *  progress, the position saved — hears of it now, as the page turn it
   *  is. The same section rendered from the same inputs yields the same
   *  CFIs (cfiOf reads a ghost's document as it reads the live one). */
  #onShown(
    detail: {
      index: number;
      fraction?: number;
      size?: number;
      range: Range | null;
    },
    turned: boolean,
  ) {
    this.#report(
      this.#locate({ ...detail, reason: turned ? "page" : "anchor" }),
    );
  }

  /** Give up a slide whose turn the live paginator has not made yet
   *  without losing the turn: the live paginator goes to the page the
   *  reader was shown. For what ends the slide but is not itself a
   *  navigation (the mode switched off, reduced motion switched on). */
  #landLive(): Promise<void> {
    const shown = this.#slide?.covering ? this.lastLocation : null;
    this.#cancelTurn();
    const target = shown ? this.resolve(shown.startCfi) : null;
    if (!target) return Promise.resolve();
    return this.paginator.goTo(withTextStart(target));
  }

  /** The live paginator is the page on screen again. Normally it stands
   *  where the ghost did and only its range (in the live document) takes
   *  the ghost's place; were it anywhere else, that is the truth and is
   *  reported. */
  #onUncovered() {
    const live = this.#liveLocation;
    const shown = this.lastLocation;
    if (!live || live === shown) return;
    if (
      shown &&
      live.index === shown.index &&
      live.startCfi === shown.startCfi
    ) {
      this.lastLocation = { ...live, reason: shown.reason };
      return;
    }
    this.#report(live);
  }
}
