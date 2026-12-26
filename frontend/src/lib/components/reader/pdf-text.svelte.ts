/**
 * What can be done with the text of a PDF while its pages are shown as
 * pictures: choosing a passage, the highlights and where they are drawn,
 * searching. The image pager knows where its pages are on screen and what
 * a gesture means; it asks here in a page's own coordinates.
 */
import { SvelteMap } from "svelte/reactivity";
import { normalize, quoteContext } from "#lib/reader/anchor.ts";
import type { Annotation } from "#lib/reader/annotations.ts";
import { normalizeCFI } from "#lib/reader/cfi.ts";
import type { Book, NavTarget } from "#lib/reader/core.ts";
import type { Point } from "#lib/reader/curl.ts";
import type { BookLoader } from "#lib/reader/loaders/types.ts";
import type { PageMark } from "#lib/reader/page-marks.ts";
import { searchPages } from "#lib/reader/page-search.ts";
import {
  around,
  PageText,
  type Box,
  type Link,
  type Piece,
} from "#lib/reader/page-text.ts";
import { cfiFromRange } from "#lib/reader/tcy.ts";
import * as CFI from "#lib/reader/vendor/foliate/epubcfi.js";
import { snapRangeToWordBounds } from "#lib/reader/word-snap.ts";
import type { SyncBackend } from "#lib/reading/sync.ts";
import type { HighlightOut } from "#lib/types.ts";
import { HIGHLIGHT_COLORS } from "./highlight-style";
import { Highlights, type Passage } from "./highlights.svelte.ts";
import type { SearchResult } from "./search";

/** The passage chosen, or the saved highlight whose menu is open. */
interface Selected {
  page: number;
  pieces: Piece[];
  /** Null while it is still being drawn out. */
  passage: Passage | null;
  existing: HighlightOut | null;
}

/** Pages whose text is kept. */
const KEPT = 60;
const FLASH_KEY = "__search-flash";
const FLASH_MS = 3000;
/** The text reader's, for the light page a PDF's always is. */
const SELECTION = {
  kind: "selection",
  color: "rgb(196, 146, 74)",
  opacity: 0.3,
} as const;

function rangeOf({ anchor }: NavTarget, doc: Document): Range | null {
  try {
    const range = typeof anchor === "function" ? anchor(doc) : null;
    return range && typeof range === "object" && "startContainer" in range
      ? range
      : null;
  } catch {
    return null;
  }
}

export class PdfText {
  readonly highlights: Highlights;
  selected: Selected | null = $state.raw(null);

  #book: Book;
  #loader: BookLoader;
  /** The file with all of the text. */
  #href: string;
  #all: Promise<string[][]> | null = null;

  /** The text of the pages at hand, the last used at the end. */
  #texts = new SvelteMap<number, PageText>();
  #loading = new Map<number, Promise<PageText | null>>();

  #marks = new SvelteMap<string, Annotation>();
  #marksByPage = $derived.by(() => {
    const pages = new Map<number, { item: Annotation; target: NavTarget }[]>();
    for (const item of this.#marks.values()) {
      const target = this.#resolve(item.cfi);
      if (!target) continue;
      const marks = pages.get(target.index) ?? [];
      marks.push({ item, target });
      pages.set(target.index, marks);
    }
    return pages;
  });
  /** What a drag draws the selection out from. */
  #from: Range | null = null;
  #flashTimer: ReturnType<typeof setTimeout> | undefined;
  #destroyed = false;

  constructor(options: {
    bookId: string;
    sync: SyncBackend;
    book: Book;
    loader: BookLoader;
    href: string;
    onchange: (list: HighlightOut[]) => void;
    onbroken: (ids: string[]) => void;
  }) {
    this.#book = options.book;
    this.#loader = options.loader;
    this.#href = options.href;
    const marks = this.#marks;
    this.highlights = new Highlights({
      ...options,
      marks: () => ({
        set: (item) => marks.set(item.key, item),
        delete: (key) => marks.delete(key),
        replaceAll(items) {
          marks.clear();
          for (const item of items) marks.set(item.key, item);
        },
      }),
    });
  }

  // ---------------------------------------------------------------- pages

  /** A page's text, fetched unless it is at hand. Null when it cannot be
   *  had; it is then asked for again the next time. */
  async page(index: number): Promise<PageText | null> {
    const kept = this.#texts.get(index);
    if (kept) return kept;
    let loading = this.#loading.get(index);
    if (!loading) {
      loading = this.#book.sections[index]
        .createDocument()
        .then((doc) => {
          const text = new PageText(doc);
          this.#texts.set(index, text);
          for (const other of this.#texts.keys()) {
            if (this.#texts.size <= KEPT) break;
            if (other !== this.selected?.page) this.#texts.delete(other);
          }
          return text;
        })
        .catch(() => null)
        .finally(() => this.#loading.delete(index));
      this.#loading.set(index, loading);
    }
    return loading;
  }

  /** Resolves once everything drawn on a page can be. */
  async marksReady(index: number) {
    if (this.#marksByPage.has(index)) await this.page(index);
  }

  #allText(): Promise<string[][]> {
    this.#all ??= this.#loader
      .loadText(this.#href)
      .then((text) => (JSON.parse(text!) as { pages: string[][] }).pages);
    this.#all.catch(() => (this.#all = null));
    return this.#all;
  }

  #resolve(cfi: string): NavTarget | null {
    try {
      return this.#book.resolveCFI(normalizeCFI(cfi));
    } catch {
      return null;
    }
  }

  #cfiOf(page: number, local: string): string {
    return CFI.joinIndir(
      this.#book.sections[page].cfi ?? CFI.fake.fromIndex(page),
      local,
    );
  }

  // ---------------------------------------------------------------- marks

  /** What is drawn over a page: its highlights and the selection. */
  marksOn(page: number): PageMark[] {
    const text = this.#texts.get(page);
    if (!text) return [];
    const marks: PageMark[] = [];
    for (const { item, target } of this.#marksByPage.get(page) ?? []) {
      const range = rangeOf(target, text.doc);
      if (range)
        marks.push({
          key: item.key,
          style: item.style as PageMark["style"],
          pieces: text.pieces(range),
        });
    }
    const { selected } = this;
    if (selected?.page === page && !selected.existing)
      marks.push({
        key: "selection",
        style: SELECTION,
        pieces: selected.pieces,
      });
    return marks;
  }

  /** Where on its page a CFI's text is. */
  async boxOf(cfi: string): Promise<Box | null> {
    const target = this.#resolve(cfi);
    const text = target && (await this.page(target.index));
    const range = text && rangeOf(target, text.doc);
    return range ? around(text.pieces(range)) : null;
  }

  /** Point the eye to a passage for a moment. */
  flash(cfi: string) {
    clearTimeout(this.#flashTimer);
    this.#marks.set(FLASH_KEY, {
      key: FLASH_KEY,
      cfi,
      style: { kind: "highlight", color: HIGHLIGHT_COLORS.orange },
    });
    this.#flashTimer = setTimeout(
      () => this.#marks.delete(FLASH_KEY),
      FLASH_MS,
    );
  }

  // ---------------------------------------------------------------- links

  linkAt(page: number, point: Point, slack: number): Link | null {
    return this.#texts.get(page)?.linkAt(point, slack) ?? null;
  }

  /** The line a link leads to, as a CFI. */
  async lineOf({ page, to }: Link): Promise<string | null> {
    const line = to && (await this.page(page))?.lineFrom(to);
    return line ? this.#cfiOf(page, cfiFromRange(line)) : null;
  }

  // ------------------------------------------------------------ selection

  isText(page: number, point: Point, slack: number): boolean {
    return !!this.#texts.get(page)?.isText(point, slack);
  }

  /** Choose the word at a point; false when there is none. */
  selectWord(page: number, point: Point, slack: number): boolean {
    const word = this.#texts.get(page)?.wordAt(point, slack);
    if (!word) return false;
    this.#from = word;
    this.#select(page, word);
    return true;
  }

  /** Begin a selection between two characters: nothing is chosen until
   *  it is drawn out. */
  selectFrom(page: number, point: Point) {
    const text = this.#texts.get(page);
    const place = text?.placeNear(point);
    if (!text || !place) return;
    this.#from = text.range(place, place);
    this.selected = null;
  }

  /** Draw the selection out to a point of the page it began on. */
  extendTo(page: number, point: Point) {
    const text = this.#texts.get(page);
    const from = this.#from;
    const place = text?.placeNear(point);
    if (!text || !from || !place) return;
    const side = from.comparePoint(place.node, place.offset);
    const range = from.cloneRange();
    if (side < 0) range.setStart(place.node, place.offset);
    else if (side > 0) range.setEnd(place.node, place.offset);
    // (What is shown is what will be saved: whole words.)
    this.#select(page, range.collapsed ? range : snapRangeToWordBounds(range));
  }

  #range: Range | null = null;
  #select(page: number, range: Range) {
    this.#range = range;
    this.selected = range.collapsed
      ? null
      : {
          page,
          pieces: this.#texts.get(page)!.pieces(range),
          passage: null,
          existing: null,
        };
  }

  /** The selection is made: its menu opens. */
  finish() {
    const { selected } = this;
    const range = this.#range;
    this.#from = this.#range = null;
    if (!selected || !range) return;
    const text = String(range).trim();
    if (!text) {
      this.selected = null;
      return;
    }
    const cfi = this.#cfiOf(selected.page, cfiFromRange(range));
    this.selected = {
      ...selected,
      passage: {
        cfi,
        text,
        ...quoteContext(range),
        sectionIndex: selected.page,
      },
      // One that covers just what a saved one does counts as that one.
      existing: this.highlights.list.find((h) => h.cfi_range === cfi) ?? null,
    };
  }

  /** Open the menu of the saved highlight at a point, if there is one. */
  openHighlight(page: number, point: Point, slack: number): boolean {
    const hit = this.#highlightAt(page, point, slack);
    if (!hit) return false;
    const { existing, pieces } = hit;
    this.selected = {
      page,
      pieces,
      passage: {
        cfi: existing.cfi_range,
        text: existing.text,
        prefix: existing.prefix ?? "",
        suffix: existing.suffix ?? "",
        sectionIndex: page,
      },
      existing,
    };
    return true;
  }

  isHighlight(page: number, point: Point): boolean {
    return !!this.#highlightAt(page, point, 0);
  }

  #highlightAt(page: number, { x, y }: Point, slack: number) {
    // The last drawn is on top.
    for (const { key, pieces } of this.marksOn(page).reverse()) {
      const existing = this.highlights.list.find((h) => h.id === key);
      const hit = pieces.some(
        (p) =>
          x >= p.x - slack &&
          x < p.x + p.width + slack &&
          y >= p.y - slack &&
          y < p.y + p.height + slack,
      );
      if (existing && hit) return { existing, pieces };
    }
    return null;
  }

  dismiss() {
    this.selected = null;
    this.#from = this.#range = null;
  }

  // --------------------------------------------------------------- search

  /** Search the book, reporting the results found so far as they come. */
  async search(
    query: string,
    label: (page: number) => string,
    onResults: (results: SearchResult[]) => void,
    signal?: AbortSignal,
  ) {
    const all: SearchResult[] = [];
    const pages = await this.#allText();
    for await (const hits of searchPages(pages, query)) {
      if (signal?.aborted) return;
      for (const { page, paragraph, start, end, excerpt } of hits)
        all.push({
          cfi: this.#cfiOf(
            page,
            `/4/${2 * (paragraph + 1)},/1:${start},/1:${end}`,
          ),
          excerpt,
          sectionLabel: label(page),
          sectionIndex: page,
        });
      onResults([...all]);
    }
  }

  // ------------------------------------------------------------ lifecycle

  /** Show the saved highlights, then see to the ones whose text is no
   *  longer where they say. */
  async start() {
    const saved = await this.highlights.load();
    if (this.#destroyed) return;
    this.highlights.show(saved);
    await this.highlights.heal(this.#book, {
      // (Not by reading every page of the book.)
      mayHold: async (quote) =>
        (await this.#allText()).flatMap((paragraphs, page) =>
          normalize(paragraphs.join("\n")).includes(quote) ? [page] : [],
        ),
    });
  }

  destroy() {
    this.#destroyed = true;
    clearTimeout(this.#flashTimer);
    this.highlights.destroy();
  }
}
