<script lang="ts">
  import {
    recallProgress,
    rememberProgress,
  } from "#lib/reader/progress-cache.ts";
  /**
   * ImagePager — the renderer for pre-paginated image books (comics packed
   * at ingest, bought image-only manga EPUBs). It never lays the wrapper
   * XHTML out: the book's pages are read as a list of images and drawn
   * straight into <img> elements, so a page is one picture fitted to the
   * screen, two pictures side by side on a wide screen, or every picture
   * stacked in a vertical scroll for webtoons. A PDF comes here too: its
   * pages are pictures drawn as they are needed (reader/pdf.ts), and what
   * text it has can be selected, highlighted and searched
   * (pdf-text.svelte.ts).
   *
   * Position is the page: the stored CFI is the page's body, the same shape
   * the current reader restores from, and the percentage is the page's
   * place in the book. Progress saves, the restore chain and the chrome
   * callbacks mirror BookReader so the page around it needs no branches
   * beyond choosing which one to mount.
   *
   * Must sit inside the reader root div (.reader-light / .reader-dark).
   */
  import { onDestroy, onMount, tick, untrack } from "svelte";
  import type { Book, NavInput, TocItem } from "#lib/reader/core.ts";
  import type { BookLoader } from "#lib/reader/loaders/types.ts";
  import { PageImageCache, type PageImages } from "#lib/reader/page-images.ts";
  import {
    buildSpreads,
    displayOrder,
    halves,
    isWide,
    pageFromPercent,
    pagePercent,
    readPages,
    spreadIndexOf,
    type PageEntry,
    type PagerDirection,
    type PagerMode,
    type PagerTurn,
  } from "#lib/reader/pages.ts";
  import {
    drawMarks,
    sheetOf,
    type MarkSheet,
    type PageMark,
    type Side,
  } from "#lib/reader/page-marks.ts";
  import { around, type Link } from "#lib/reader/page-text.ts";
  import {
    PageNotWanted,
    pageNumber,
    PdfPageImages,
    release,
    type Size,
  } from "#lib/reader/pdf.ts";
  import {
    PageCurl,
    type CurlDirection,
    type CurlSheet,
    type Point,
  } from "#lib/reader/curl.ts";
  import {
    flattenToc,
    tocLabelForSection,
    type TocEntry,
  } from "#lib/reader/toc.ts";
  import {
    cfiOf as cfiOfLocator,
    locatorFromCfi,
  } from "#lib/reading/locator.ts";
  import type {
    ProgressSave,
    ProgressState,
    SyncBackend,
  } from "#lib/reading/sync.ts";
  import { toastStore } from "#lib/stores/toast.ts";
  import type { HighlightOut } from "#lib/types.ts";
  import * as m from "#lib/paraglide/messages.js";
  import Spinner from "#lib/components/Spinner.svelte";
  import { placeMenu } from "./highlight-menu-position";
  import HighlightMenu from "./HighlightMenu.svelte";
  import HighlightNoteEditor from "./HighlightNoteEditor.svelte";
  import { copyPassage } from "./highlights.svelte.ts";
  import { PdfText } from "./pdf-text.svelte.ts";
  import type { SearchResult } from "./search";

  let {
    bookId,
    sync,
    book,
    loader,
    pages: prepared = null,
    pdf = null,
    text = null,
    initialCfi = null,
    darkMode = false,
    mode = "single",
    direction = "auto",
    shift = false,
    padding = 0,
    pageTurn = "instant",
    offline = false,
    onready,
    onerror,
    ontap,
    ontoc,
    onchapter,
    onprogress,
    onactivity,
    onticks,
    ondirection,
    onrestorefallback,
    onkosyncposition,
    onpeekchange,
    onhighlightschange,
    onbrokenhighlights,
    onshare,
    oncompanion,
    onatend,
    onbookend,
  }: {
    bookId: string;
    sync: SyncBackend;
    /** The parsed book, handed over by BookReader when it found the layout
     *  pre-paginated; the pager reads its spine and never renders it. */
    book: Book;
    loader: BookLoader;
    /** The page list when the caller already read it (the image-book
     *  fallback claim); null reads it here. */
    pages?: PageEntry[] | null;
    /** The PDF the pages are drawn from (its path in the book). */
    pdf?: string | null;
    /** The file with the PDF's text; null when it has none that can be
     *  pointed at, and everything to do with text stays away. */
    text?: string | null;
    /** Explicit jump target (a highlight from the detail page): a visit,
     *  as in BookReader. */
    initialCfi?: string | null;
    darkMode?: boolean;
    mode?: PagerMode;
    /** Overrides the book's page-progression direction. */
    direction?: PagerDirection;
    /** Double page: pair from the first page instead of showing it alone. */
    shift?: boolean;
    /** Space kept around the pages, px: the pictures shrink to fit inside. */
    padding?: number;
    /** How a paged book turns: at once, or a sheet curled over the spine. */
    pageTurn?: PagerTurn;
    offline?: boolean;
    /** First page shown. */
    onready?: () => void;
    onerror?: (error: Error) => void;
    /** A tap outside the page-turn zones (the chrome toggles). */
    ontap?: () => void;
    ontoc?: (toc: TocItem[]) => void;
    onchapter?: (chapter: {
      href: string | null;
      label: string | null;
    }) => void;
    onprogress?: (p: { cfi: string; percentage: number }) => void;
    /** A user move (reading activity). */
    onactivity?: () => void;
    onticks?: (ticks: number[]) => void;
    ondirection?: (rtl: boolean, vertical: boolean) => void;
    onrestorefallback?: (percentage: number) => void;
    /** A newer position bridged from an e-reader: adopted outright when
     *  the book was never read here (autoJumped), otherwise offered. */
    onkosyncposition?: (detail: {
      percentage: number;
      device: string | null;
      sectionIndex: number | null;
      xpointer: string | null;
      autoJumped: boolean;
      localPercentage?: number;
    }) => void;
    /** The rest as BookReader has them. */
    onpeekchange?: (peek: { percentage: number | null } | null) => void;
    onhighlightschange?: (highlights: HighlightOut[]) => void;
    onbrokenhighlights?: (ids: string[]) => void;
    onshare?: (highlight: HighlightOut) => void;
    oncompanion?: (detail: { cfiRange: string; text: string }) => void;
    /** The last page is on screen. */
    onatend?: () => void;
    /** A forward turn past the last page. */
    onbookend?: () => void;
  } = $props();

  const SAVE_DEBOUNCE_MS = 2000;
  const PROGRESS_SAVE_INTERVAL_MS = 30_000;
  const TAP_ZONE = 0.25;
  const SWIPE_THRESHOLD = 50;
  const MOVE_THRESHOLD = 10;
  const DOUBLE_TAP_MS = 300;
  const MAX_SCALE = 5;
  const ZOOM_STEP = 2.5;
  /** The vertical strip's widest. */
  const STRIP_WIDTH = 900;

  let pages = $state<PageEntry[]>([]);
  let pageIndex = $state(0);
  let container = $state<HTMLDivElement | null>(null);
  let scroller = $state<HTMLDivElement | null>(null);
  let containerWidth = $state(0);
  let containerHeight = $state(0);
  let urls = $state<Record<number, string>>({});
  let failed = $state<Record<number, boolean>>({});
  let pageEls: Record<number, HTMLElement> = {};
  let tocEntries: TocEntry[] = [];
  let cache: PageImages | null = null;
  let destroyed = false;
  let restoring = false;
  let started = $state(false);
  // Set on any user move. Decides whether an e-reader position found at
  // open still gets adopted outright or is only offered.
  let userNavigated = false;
  // Still on the page the book was saved at and opened to. Nothing is saved
  // then: a pair is named by its first page, which may be the one before
  // (as BookReader's savedPlace).
  let atSavedPlace = false;
  // Peek: a jump to a highlight is a visit, not a move (see BookReader).
  // Where the reader was, and whether saves are held until they return or
  // turn a page here.
  let peekReturn: { page: number; percentage: number } | null = null;
  let peekSaveHold = false;
  /** Bumped by every move. */
  let visits = 0;
  // Position bridged from an e-reader (kosync), newer than the stored CFI.
  let kosyncMarker: {
    percentage: number;
    device: string | null;
    sectionIndex: number | null;
    xpointer: string | null;
  } | null = null;
  let kosyncAutoJump = false;
  let progressTimer: ReturnType<typeof setInterval> | null = null;
  let saveDebounceTimer: ReturnType<typeof setTimeout> | null = null;
  let scrollFrame: number | null = null;
  let resizeObserver: ResizeObserver | null = null;
  let quietScrollUntil = 0;
  let quietTimer: ReturnType<typeof setTimeout> | null = null;

  const rtl = $derived(
    direction === "auto" ? book.dir === "rtl" : direction === "rtl",
  );
  /** "paged" for single/double; otherwise the continuous strip's axis. */
  const flow = $derived(
    mode === "single" || mode === "double" ? "paged" : mode,
  );
  const continuous = $derived(flow !== "paged");
  const horizontal = $derived(mode === "horizontal");
  const total = $derived(pages.length);
  const twoPage = $derived(mode === "double");
  const spreads = $derived(buildSpreads(pages, twoPage, rtl, shift));
  const spreadIndex = $derived(spreadIndexOf(spreads, pageIndex));
  const current = $derived(spreads[spreadIndex] ?? []);
  const shown = $derived(displayOrder(halves(current, twoPage, shift), rtl));
  const atEnd = $derived(total > 0 && spreadIndex >= spreads.length - 1);
  // Whole percents: the chrome prints this number.
  const percentage = $derived(Math.round(pagePercent(pageIndex, total)));

  // ----------------------------------------------------------------- zoom

  let scale = $state(1);
  let tx = $state(0);
  let ty = $state(0);

  function resetZoom() {
    scale = 1;
    tx = 0;
    ty = 0;
  }

  function clampPan() {
    const maxX = ((scale - 1) * containerWidth) / 2;
    const maxY = ((scale - 1) * containerHeight) / 2;
    tx = Math.min(maxX, Math.max(-maxX, tx));
    ty = Math.min(maxY, Math.max(-maxY, ty));
  }

  /** Zoom to `next` keeping the point under (px, py) — container-relative,
   *  measured from its centre — where it is. */
  function zoomAt(next: number, px: number, py: number) {
    const target = Math.min(MAX_SCALE, Math.max(1, next));
    const ratio = target / scale;
    tx = px - (px - tx) * ratio;
    ty = py - (py - ty) * ratio;
    scale = target;
    if (scale === 1) {
      tx = 0;
      ty = 0;
    } else clampPan();
  }

  function centreRelative(clientX: number, clientY: number): [number, number] {
    const rect = container?.getBoundingClientRect();
    if (!rect) return [0, 0];
    return [
      clientX - rect.left - rect.width / 2,
      clientY - rect.top - rect.height / 2,
    ];
  }

  // ------------------------------------------------------------ navigation

  function pageAt(index: number): PageEntry | null {
    return pages[Math.min(total - 1, Math.max(0, index))] ?? null;
  }

  function labelFor(index: number, spread: readonly PageEntry[]): string {
    const first = spread[0]?.index ?? index;
    const last = spread[spread.length - 1]?.index ?? index;
    const range = first === last ? `${first + 1}` : `${first + 1}–${last + 1}`;
    const chapter = tocLabelForSection(
      tocEntries,
      pageAt(index)?.sectionIndex ?? 0,
    );
    const counter = `${range} / ${total}`;
    return chapter ? `${chapter} · ${counter}` : counter;
  }

  function emitPosition() {
    const page = pageAt(pageIndex);
    if (!page) return;
    onprogress?.({ cfi: page.cfi, percentage });
    onchapter?.({ href: page.href, label: labelFor(pageIndex, current) });
  }

  /** Land on a page: a user move counts as reading, a restore or a visit
   *  does not. */
  function goToPage(index: number, reason: "user" | "restore" | "visit") {
    if (!total) return;
    visits++;
    const clamped = Math.min(total - 1, Math.max(0, index));
    // A pair opens on its first page in reading order so the spread it
    // belongs to is stable across resizes.
    const spread = spreads[spreadIndexOf(spreads, clamped)];
    const wasAtEnd = atEnd;
    if (reason !== "visit") atSavedPlace = false;
    pageIndex = spread?.[0]?.index ?? clamped;
    resetZoom();
    words?.dismiss();
    emitPosition();
    if (continuous) scrollToPage(pageIndex);
    if (reason === "user") {
      userNavigated = true;
      peekSaveHold = false;
      onactivity?.();
      debouncedSave();
    }
    if (atEnd && !wasAtEnd) onatend?.();
  }

  export function next() {
    if (spreadIndex >= spreads.length - 1) {
      onbookend?.();
      return;
    }
    if (curlStep(1)) return;
    goToPage(spreads[spreadIndex + 1][0].index, "user");
  }

  export function prev() {
    if (spreadIndex <= 0) return;
    if (curlStep(-1)) return;
    goToPage(spreads[spreadIndex - 1][0].index, "user");
  }

  /** The page on the left / right of the screen: reading direction decides
   *  which one is "forward". */
  function goLeft() {
    if (rtl) next();
    else prev();
  }
  function goRight() {
    if (rtl) prev();
    else next();
  }

  function pageForCfi(cfi: string): number | null {
    try {
      const index = book.resolveCFI(cfi)?.index;
      if (typeof index !== "number") return null;
      return pages.find((p) => p.sectionIndex === index)?.index ?? null;
    } catch {
      return null;
    }
  }

  function pageForTarget(target: NavInput | string): number | null {
    if (typeof target === "number")
      return pages.find((p) => p.sectionIndex === target)?.index ?? null;
    if (typeof target === "object")
      return pages.find((p) => p.sectionIndex === target.index)?.index ?? null;
    if (target.startsWith("epubcfi(")) return pageForCfi(target);
    try {
      const index = book.resolveHref(target)?.index;
      if (typeof index !== "number") return null;
      return pages.find((p) => p.sectionIndex === index)?.index ?? null;
    } catch {
      return null;
    }
  }

  /** Jump to a CFI, a TOC href or a spine index. Resolves to whether the
   *  target was found. */
  export function goTo(target: NavInput | string): boolean {
    const index = pageForTarget(target);
    if (index == null) return false;
    goToPage(index, "user");
    return true;
  }

  export function displayChapter(target: NavInput | string) {
    goTo(target);
  }

  function startPeek(page: number, percentage: number) {
    peekReturn = { page, percentage };
    peekSaveHold = true;
    onpeekchange?.({ percentage });
  }

  export function returnFromPeek() {
    const peek = peekReturn;
    if (!peek) return;
    peekReturn = null;
    peekSaveHold = false;
    onpeekchange?.(null);
    // (Back to the saved position: as at opening, no move.)
    const saved = atSavedPlace;
    goToPage(peek.page, "restore");
    atSavedPlace = saved;
    if (!saved) debouncedSave();
  }

  /** Jump to a highlight as a visit: the pre-jump position stays the
   *  saved progress (and the pill's return target) until the reader turns
   *  a page. */
  export async function displayHighlight(hl: HighlightOut) {
    const index = pageForTarget(
      words?.highlights.sectionOfBroken(hl) ?? hl.cfi_range,
    );
    if (index == null) return;
    if (!peekSaveHold) startPeek(pageIndex, percentage);
    userNavigated = true;
    goToPage(index, "visit");
    await reveal(hl.cfi_range);
  }

  /** Go where a link leads. Within the book that is a visit too: a note
   *  or a figure is looked at, and then one reads on. */
  async function follow(link: Link) {
    if (link.url) {
      addressToOpen = link.url;
      return;
    }
    if (!words || !pages[link.page]) return;
    if (!peekSaveHold) startPeek(pageIndex, percentage);
    userNavigated = true;
    goToPage(link.page, "visit");
    const visit = visits;
    const line = await words.lineOf(link);
    // (Gone elsewhere since.)
    if (!line || visit !== visits) return;
    words.flash(line);
    await reveal(line);
  }

  export async function removeHighlight(hl: HighlightOut) {
    await words?.highlights.remove(hl);
  }

  /** Search the book, reporting the results found so far as they come. */
  export async function searchBook(
    query: string,
    onResults: (results: SearchResult[]) => void,
    signal?: AbortSignal,
  ): Promise<void> {
    const label = (page: number) => {
      const chapter = tocLabelForSection(tocEntries, page);
      const number = m.reader_search_page({ page: page + 1 });
      return chapter ? `${chapter} · ${number}` : number;
    };
    await words?.search(query, label, onResults, signal);
  }

  /** Jump to a hit and flash the matched text so the eye finds it. */
  export async function displaySearchResult(cfi: string) {
    if (!goTo(cfi)) return;
    words?.flash(cfi);
    await reveal(cfi);
  }

  export async function displayPercentage(pct: number): Promise<boolean> {
    if (!total) return false;
    goToPage(pageFromPercent(pct, total), "restore");
    return true;
  }

  /** The scrubber: a seek is the reader choosing to read elsewhere. */
  export async function seekPercentage(pct: number): Promise<boolean> {
    if (!total) return false;
    goToPage(pageFromPercent(pct, total), "user");
    return true;
  }

  /**
   * Jump to an e-reader position bridged from kosync. A page is one spine
   * item, so the device's section hint is the page itself; the percentage
   * only when the hint is missing or names no page. The xpointer points
   * into the wrapper XHTML and adds nothing a page does not. Saved at once
   * (no activity credit): the save clears the server's marker, which would
   * otherwise offer the same jump on every open.
   */
  export async function displayKosyncPosition(
    pct: number,
    sectionIndex: number | null,
    _xpointer: string | null = null,
  ): Promise<boolean> {
    if (!total) return false;
    const index = sectionIndex == null ? null : pageForTarget(sectionIndex);
    goToPage(index ?? pageFromPercent(pct, total), "restore");
    await saveProgress(false);
    return true;
  }

  /**
   * Act on an e-reader position bridged from kosync, as BookReader does.
   * Never read here → adopt the device position outright; otherwise
   * (positions meaningfully apart) let the page offer the jump — the
   * saved page stays authoritative until the user accepts.
   */
  async function resolveKosyncMarker() {
    if (!kosyncMarker) return;
    const marker = kosyncMarker;
    kosyncMarker = null;
    if (kosyncAutoJump && !userNavigated) {
      if (
        await displayKosyncPosition(
          marker.percentage,
          marker.sectionIndex,
          marker.xpointer,
        )
      ) {
        onkosyncposition?.({ ...marker, autoJumped: true });
      }
      return;
    }
    const here = pagePercent(pageIndex, total);
    // The device's page when it names one: its percentage counts pages
    // its own way, and the same page can come out a few percent apart.
    const at =
      marker.sectionIndex == null ? null : pageForTarget(marker.sectionIndex);
    if (
      at != null ? at !== pageIndex : Math.abs(marker.percentage - here) > 1
    ) {
      onkosyncposition?.({
        ...marker,
        autoJumped: false,
        localPercentage: here,
      });
    }
  }

  export function chapterAtPercentage(pct: number): string | null {
    if (!total) return null;
    const index = pageFromPercent(pct, total);
    return labelFor(index, spreads[spreadIndexOf(spreads, index)] ?? []);
  }

  export function getCurrentCfi(): string {
    return pageAt(pageIndex)?.cfi ?? "";
  }

  // ------------------------------------------------------------------ text

  // (Given with the book, and for good.)
  const words = untrack(() =>
    text
      ? new PdfText({
          bookId,
          sync,
          book,
          loader,
          href: text,
          onchange: (list) => onhighlightschange?.(list),
          onbroken: (ids) => onbrokenhighlights?.(ids),
        })
      : null,
  );

  /** Where a page's picture is on the screen: its top left in client
   *  coordinates, and how large a point of the page is. */
  function placeOf(page: PageEntry): (Point & { scale: number }) | null {
    const box = container
      ?.querySelector(`[data-page="${page.index}"]`)
      ?.getBoundingClientRect();
    if (!box || !page.width || !page.height) return null;
    const scale = Math.min(box.width / page.width, box.height / page.height);
    const room = box.width - page.width * scale;
    const side = sideOf(page);
    return {
      x: box.left + (side === "left" ? 0 : side === "right" ? room : room / 2),
      y: box.top + (box.height - page.height * scale) / 2,
      scale,
    };
  }

  /** Which side of its half (or of the screen) a page lies against. */
  function sideOf(page: PageEntry): Side {
    if (continuous || shown.length < 2) return "center";
    return shown[0]?.index === page.index ? "right" : "left";
  }

  /** A point of the screen on the page `index`, in the page's own points;
   *  `slack`: as far as a pointer may be off what it points at. */
  function pointOn(index: number, e: { clientX: number; clientY: number }) {
    const place = placeOf(pages[index]);
    return (
      place && {
        x: (e.clientX - place.x) / place.scale,
        y: (e.clientY - place.y) / place.scale,
        scale: place.scale,
      }
    );
  }

  const SLACK = { mouse: 2, touch: 10 };

  /** The page under a point of the screen, and the point on it. */
  function pageUnder(e: PointerEvent) {
    const candidates = continuous ? [...near].map((i) => pages[i]) : current;
    for (const page of candidates) {
      const point = pointOn(page.index, e);
      if (
        point &&
        point.x >= 0 &&
        point.y >= 0 &&
        point.x <= page.width! &&
        point.y <= page.height!
      )
        return {
          index: page.index,
          point,
          slack:
            (e.pointerType === "mouse" ? SLACK.mouse : SLACK.touch) /
            point.scale,
        };
    }
    return null;
  }

  // The text of the pages at hand: the ones on screen, to be pointed at,
  // and those a turn away, for what is marked on them.
  $effect(() => {
    if (!words || !started || flow !== "paged") return;
    const at = spreadIndex;
    const wanted = [at, at + 1, at - 1].flatMap((i) => spreads[i] ?? []);
    untrack(() => {
      for (const { index } of wanted) void words.page(index);
    });
  });
  // On a strip, those it rests at.
  const TEXT_REST_MS = 150;
  let textTimer: ReturnType<typeof setTimeout> | undefined;
  function readNear() {
    if (!words) return;
    clearTimeout(textTimer);
    textTimer = setTimeout(() => {
      for (const index of near) void words.page(index);
    }, TEXT_REST_MS);
  }

  /** On a strip, bring a passage of the page just gone to on screen. */
  async function reveal(cfi: string) {
    if (!continuous || !words) return;
    const index = pageForCfi(cfi);
    const top = scrollOffset();
    const box = await words.boxOf(cfi);
    // (Gone elsewhere since.)
    if (index == null || !box || !scroller || scrollOffset() !== top) return;
    const place = placeOf(pages[index]);
    if (!place) return;
    const view = scroller.getBoundingClientRect();
    const [start, size, span] = horizontal
      ? [
          place.x + box.x * place.scale - view.left,
          box.width * place.scale,
          view.width,
        ]
      : [
          place.y + box.y * place.scale - view.top,
          box.height * place.scale,
          view.height,
        ];
    const edge = span / 10;
    if (start >= edge && start + size <= span - edge) return;
    // Its middle to the middle; of a long one, its beginning to the top.
    const by = Math.min(start + size / 2 - span / 2, start - edge);
    quietScrollUntil = performance.now() + 600;
    scroller.scrollBy(horizontal ? { left: by } : { top: by });
    restedAt = scrollOffset();
  }

  // The menu stands by its passage wherever that goes: enlarged, moved,
  // scrolled.
  const menu = $derived(words?.selected?.passage ? words.selected : null);
  let menuEl = $state<HTMLDivElement | null>(null);
  let menuAt = $state({ x: 0, y: 0 });
  let scrolls = $state(0);
  $effect(() => {
    if (!menu) return;
    void [scale, tx, ty, scrolls, mode, padding, shift, rtl];
    const place = placeOf(pages[menu.page]);
    const origin = container?.getBoundingClientRect();
    const box = around(menu.pieces);
    if (!place || !origin || !box) return;
    const left = place.x + box.x * place.scale - origin.left;
    const top = place.y + box.y * place.scale - origin.top;
    const right = left + box.width * place.scale;
    const bottom = top + box.height * place.scale;
    if (
      right <= 0 ||
      bottom <= 0 ||
      left >= containerWidth ||
      top >= containerHeight
    ) {
      words?.dismiss();
      return;
    }
    // (Of what shows of it.)
    menuAt = placeMenu(
      {
        x: (Math.max(0, left) + Math.min(containerWidth, right)) / 2,
        y: Math.max(0, top) - 8,
      },
      menuEl,
      containerWidth,
      !!menu.existing,
    );
  });

  async function handleHighlight(raw?: string) {
    const passage = menu?.passage;
    words?.dismiss();
    return (passage && words?.highlights.create(passage, raw)) || null;
  }

  function handleRestyle(raw: string) {
    const target = menu?.existing ?? null;
    words?.dismiss();
    void words?.highlights.restyle(target, raw);
  }

  async function handleNote() {
    if (!words) return;
    const target = menu?.existing;
    if (target) words.dismiss();
    // New selection: create the highlight first, then attach the note.
    const noted = target ?? (await handleHighlight());
    if (noted) words.highlights.noted = noted;
  }

  function handleRemoveHighlight() {
    const target = menu?.existing ?? null;
    words?.dismiss();
    void words?.highlights.removeAndSay(target);
  }

  function handleCopy() {
    const text = menu?.passage?.text ?? "";
    words?.dismiss();
    void copyPassage(text);
  }

  function handleShare() {
    const target = menu?.existing;
    words?.dismiss();
    if (target) onshare?.(target);
  }

  function handleCompanion() {
    const passage = menu?.passage;
    words?.dismiss();
    if (passage) oncompanion?.({ cfiRange: passage.cfi, text: passage.text });
  }

  /** Ctrl+C. (Safari asks beforehand whether there is anything to copy.) */
  function handleCopyKey(e: Event) {
    const passage = menu?.passage;
    if (!passage || !getSelection()?.isCollapsed) return;
    e.preventDefault();
    if (e.type !== "copy") return;
    (e as ClipboardEvent).clipboardData?.setData("text/plain", passage.text);
    words?.dismiss();
    toastStore.success(m.highlight_copied());
  }

  /** The marks of a page, on the element that has its picture's box. */
  function pageMarks(
    host: HTMLElement,
    wanted: {
      page: PageEntry;
      marks: PageMark[];
      sheets: readonly MarkSheet[];
    },
  ) {
    const update = ({ page, marks, sheets }: typeof wanted) =>
      host.replaceChildren(
        ...sheets
          .map((sheet) => drawMarks(marks, sheet, page, sideOf(page)))
          .filter((svg) => svg !== null),
      );
    update(wanted);
    return { update };
  }

  /** What is marked on a page whose picture is there. */
  function marksOn(page: PageEntry | null): PageMark[] {
    return words && page && urls[page.index] ? words.marksOn(page.index) : [];
  }
  const shownMarks = $derived(continuous ? [] : shown.map(marksOn));

  // ------------------------------------------------- selecting by hand

  // A finger that rests on a word selects it, and drawn on it selects
  // further; a mouse selects from where it is pressed on the text.
  const LONG_PRESS_MS = 300;
  const MOUSE_THRESHOLD = 3;
  let press: {
    pointer: number;
    index: number;
    x: number;
    y: number;
    slack: number;
    timer: ReturnType<typeof setTimeout> | undefined;
    /** It draws a selection, and nothing else a drag could do. */
    selecting: boolean;
    /** The finger has left the word it rested on. */
    drawn: boolean;
  } | null = null;
  // The release opened a menu: the click a browser makes of it, which may
  // land on that menu, is not wanted.
  let swallowClick = false;
  /** A link out of the book, opened by the click that follows the tap: iOS
   *  opens nothing on the touch itself. */
  let addressToOpen: string | null = null;
  function openAddress() {
    if (addressToOpen) window.open(addressToOpen, "_blank", "noopener");
    addressToOpen = null;
  }
  /** What the mouse is over. */
  let over = $state<"text" | "pointer" | null>(null);

  function beginPress(e: PointerEvent) {
    swallowClick = false;
    addressToOpen = null;
    dropPress();
    if (!words || curlBusy || !e.isPrimary) return;
    const under = pageUnder(e);
    if (!under) return;
    const { index, point, slack } = under;
    const mouse = e.pointerType === "mouse";
    if (mouse && !words.isText(index, point, slack)) return;
    const started = (press = {
      pointer: e.pointerId,
      index,
      x: e.clientX,
      y: e.clientY,
      slack,
      timer: undefined,
      selecting: false,
      drawn: false,
    } as NonNullable<typeof press>);
    if (mouse) return;
    started.timer = setTimeout(() => {
      if (press !== started) return;
      if (!curlBusy && words.selectWord(index, point, slack))
        started.selecting = true;
      else press = null;
    }, LONG_PRESS_MS);
  }

  /** Whether the pointer is drawing a selection. */
  function movePress(e: PointerEvent): boolean {
    if (!words || press?.pointer !== e.pointerId) return false;
    const far = Math.hypot(e.clientX - press.x, e.clientY - press.y);
    if (!press.selecting) {
      if (e.pointerType !== "mouse") {
        if (far > MOVE_THRESHOLD) dropPress();
        return false;
      }
      if (far < MOUSE_THRESHOLD) return false;
      const from = pointOn(press.index, { clientX: press.x, clientY: press.y });
      if (!from) return false;
      words.selectFrom(press.index, from);
      press.selecting = true;
    }
    if (e.pointerType === "mouse" || far > MOVE_THRESHOLD) press.drawn = true;
    const to = press.drawn && pointOn(press.index, e);
    if (to) words.extendTo(press.index, to);
    return true;
  }

  /** The pointer is up, or was taken away. Whether it drew a selection. */
  function endPress(): boolean {
    const selecting = !!press?.selecting;
    dropPress();
    if (selecting) {
      words?.finish();
      swallowClick = true;
    }
    return selecting;
  }

  function dropPress() {
    clearTimeout(press?.timer);
    press = null;
  }

  function isSecondTap(e: PointerEvent): boolean {
    return (
      !!lastTap &&
      performance.now() - lastTap.at < DOUBLE_TAP_MS &&
      Math.hypot(lastTap.x - e.clientX, lastTap.y - e.clientY) < 30
    );
  }

  /** What a tap means to the text comes before anything else it could
   *  mean: it closes an open menu, opens the one of the highlight it is
   *  on, follows a link, and the second of two clicks selects the word. */
  function tapText(e: PointerEvent): boolean {
    if (!words) return false;
    if (menu) {
      words.dismiss();
      lastTap = null;
      return true;
    }
    const under = curlBusy ? null : pageUnder(e);
    if (!under) return false;
    const { index, point, slack } = under;
    // (A tap beside a highlight is not on it, but by a finger's breadth.)
    if (words.openHighlight(index, point, slack / 2)) {
      swallowClick = true;
      lastTap = null;
      return true;
    }
    const link = words.linkAt(index, point, slack);
    if (link) {
      lastTap = null;
      void follow(link);
      return true;
    }
    if (
      e.pointerType === "mouse" &&
      isSecondTap(e) &&
      words.selectWord(index, point, slack)
    ) {
      words.finish();
      lastTap = null;
      return true;
    }
    return false;
  }

  function hover(e: PointerEvent) {
    if (!words || e.pointerType !== "mouse" || e.buttons) return;
    const under = curlBusy ? null : pageUnder(e);
    over =
      under &&
      (words.isHighlight(under.index, under.point) ||
        words.linkAt(under.index, under.point, 0))
        ? "pointer"
        : under && words.isText(under.index, under.point, under.slack)
          ? "text"
          : null;
  }

  // Heard before the browser acts on them: a strip does not scroll under
  // a finger that draws a selection (iOS decides that by the touch
  // events), and no click follows one that opened a menu.
  $effect(() => {
    const el = container;
    if (!el || !words) return;
    const hold = (e: TouchEvent) => {
      if (press?.selecting && e.cancelable) e.preventDefault();
    };
    const end = (e: TouchEvent) => {
      if (swallowClick && e.cancelable) e.preventDefault();
      swallowClick = false;
    };
    el.addEventListener("touchmove", hold, { passive: false });
    el.addEventListener("touchend", end, { passive: false });
    window.addEventListener("beforecopy", handleCopyKey);
    return () => {
      window.removeEventListener("beforecopy", handleCopyKey);
      el.removeEventListener("touchmove", hold);
      el.removeEventListener("touchend", end);
    };
  });

  // ---------------------------------------------------------------- images

  async function loadImage(page: PageEntry) {
    if (!cache || !page.image) return;
    // (A PDF's page is asked for each time: the one there may be drawn for
    // another size, and one that failed may be there now.)
    if (pdf) delete failed[page.index];
    else if (urls[page.index] || failed[page.index]) return;
    try {
      const url = await cache.get(page.image);
      if (destroyed) return;
      urls[page.index] = url;
    } catch (e) {
      if (!destroyed && !(e instanceof PageNotWanted))
        failed[page.index] = true;
    }
  }

  /** The room a page has on screen, in device pixels: a PDF's page is
   *  drawn to fit it. (Not enlarged: see the detail below.) */
  function roomFor(page: PageEntry): Size {
    const width = containerWidth - 2 * padding;
    const height = containerHeight - 2 * padding;
    const room = {
      single: { width, height },
      double: { width: isWide(page) ? width : width / 2, height },
      horizontal: { width: Infinity, height },
      vertical: {
        width: Math.min(STRIP_WIDTH, containerWidth) - 2 * padding,
        height: Infinity,
      },
      webtoon: { width, height: Infinity },
    }[mode];
    return {
      width: Math.max(1, room.width * devicePixelRatio),
      height: Math.max(1, room.height * devicePixelRatio),
    };
  }

  function roomForPath(path: string): Size {
    return roomFor(pages[pageNumber(path) - 1]);
  }

  function handlePictureChange(path: string, url: string | null) {
    const index = pageNumber(path) - 1;
    if (!url) delete urls[index];
    else if (urls[index]) urls[index] = url;
  }

  /** A revoked or broken object URL: drop it so the next look reloads. */
  function handleImageError(page: PageEntry) {
    delete urls[page.index];
    void loadImage(page);
  }

  /** The room for the pages changed: a PDF's are drawn again. */
  function trackRoom() {
    if (pdf) void [mode, padding, containerWidth, containerHeight];
  }

  // Paged: the pages on screen, then the neighbours either side.
  $effect(() => {
    if (flow !== "paged" || !started) return;
    trackRoom();
    const wanted = [...current];
    for (const p of wanted) void loadImage(p);
    const ahead = spreads[spreadIndex + 1] ?? [];
    const behind = spreads[spreadIndex - 1] ?? [];
    const further = spreads[spreadIndex + 2] ?? [];
    cache?.prefetch([...ahead, ...behind, ...further].map((p) => p.image));
  });

  // Scroll: pages near the viewport, tracked by an IntersectionObserver.
  let observer: IntersectionObserver | null = null;
  /** The pages near the viewport. */
  const near = new Set<number>();
  $effect(() => {
    if (!continuous || !started || !scroller) return;
    const root = scroller;
    const io = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          const index = Number((entry.target as HTMLElement).dataset.page);
          if (!entry.isIntersecting) {
            near.delete(index);
            continue;
          }
          near.add(index);
          const page = pageAt(index);
          if (page && !pdf) void loadImage(page);
        }
        if (pdf) drawNear();
        readNear();
      },
      { root, rootMargin: horizontal ? "0px 150%" : "150% 0px" },
    );
    observer = io;
    for (const el of Object.values(pageEls)) io.observe(el);
    return () => {
      io.disconnect();
      observer = null;
      near.clear();
    };
  });

  /** A PDF's pages near the viewport, the nearest first; those that have
   *  left are not drawn any more. */
  function drawNear() {
    const from = pageIndex;
    const byDistance = [...near].sort(
      (a, b) => Math.abs(a - from) - Math.abs(b - from),
    );
    for (const index of byDistance) void loadImage(pages[index]);
    cache?.prefetch([]);
  }
  $effect(() => {
    if (!pdf || !continuous || !started) return;
    trackRoom();
    untrack(drawNear);
  });

  // The pages of a PDF, enlarged: once the gesture rests, what is on
  // screen is drawn as large as it is shown and laid over the picture,
  // until something moves.
  const DETAIL_REST_MS = 200;
  let detailHost = $state<HTMLDivElement | null>(null);
  $effect(() => {
    const host = detailHost;
    void [tx, ty, containerWidth, containerHeight, padding];
    if (!host || scale === 1 || !current.every((p) => urls[p.index])) return;
    const abort = new AbortController();
    const timer = setTimeout(() => {
      for (const page of untrack(() => current))
        void drawDetail(page, host, abort.signal);
    }, DETAIL_REST_MS);
    return () => {
      clearTimeout(timer);
      abort.abort();
      for (const canvas of host.querySelectorAll("canvas")) release(canvas);
      host.replaceChildren();
    };
  });

  async function drawDetail(
    page: PageEntry,
    host: HTMLElement,
    signal: AbortSignal,
  ) {
    const img = pageImage(page);
    if (!(cache instanceof PdfPageImages) || !page.image || !img) return;
    // Where the picture is on screen, inside its box, in device pixels.
    const dpr = devicePixelRatio;
    const origin = host.getBoundingClientRect();
    const box = img.getBoundingClientRect();
    const whole = Math.min(
      box.width / img.naturalWidth,
      box.height / img.naturalHeight,
    );
    const width = img.naturalWidth * whole * dpr;
    const height = img.naturalHeight * whole * dpr;
    const left = (box.left - origin.left) * dpr + (box.width * dpr - width) / 2;
    const top = (box.top - origin.top) * dpr + (box.height * dpr - height) / 2;
    // The part of it that shows, on whole pixels.
    const x = Math.max(0, Math.floor(left));
    const y = Math.max(0, Math.floor(top));
    const part = {
      x: x - left,
      y: y - top,
      width: Math.floor(Math.min(origin.width * dpr, left + width)) - x,
      height: Math.floor(Math.min(origin.height * dpr, top + height)) - y,
    };
    if (part.width < 1 || part.height < 1) return;
    try {
      const canvas = await cache.drawPart(page.image, width, part, signal);
      Object.assign(canvas.style, {
        position: "absolute",
        left: `${x / dpr}px`,
        top: `${y / dpr}px`,
        width: `${part.width / dpr}px`,
        height: `${part.height / dpr}px`,
      });
      host.append(canvas);
    } catch {
      // The picture stays as it is.
    }
  }

  function pageImage(page: PageEntry): HTMLImageElement | null {
    return (
      container?.querySelector<HTMLImageElement>(
        `[data-page="${page.index}"] img`,
      ) ?? null
    );
  }

  function registerPage(el: HTMLElement, index: number) {
    pageEls[index] = el;
    observer?.observe(el);
    return {
      destroy() {
        observer?.unobserve(el);
        near.delete(index);
        delete pageEls[index];
      },
    };
  }

  function scrollToPage(index: number) {
    const el = pageEls[index];
    const root = scroller;
    if (!el || !root) return;
    quietScrollUntil = performance.now() + 600;
    if (horizontal) el.scrollIntoView({ inline: "start", block: "nearest" });
    else root.scrollTop = el.offsetTop;
    restedAt = scrollOffset();
  }

  /** How far the strip has been scrolled, and how far it was after the
   *  last jump. */
  function scrollOffset(): number {
    return (horizontal ? scroller?.scrollLeft : scroller?.scrollTop) ?? 0;
  }
  let restedAt = 0;

  /** The page under the middle of the viewport becomes the position. A
   *  programmatic scroll (restore, flow switch) is quiet for a moment; a
   *  scroll landing inside that window is re-read once it closes. */
  function handleScroll() {
    if (scrollFrame != null) return;
    scrollFrame = requestAnimationFrame(() => {
      scrollFrame = null;
      scrolls++;
      readScrollPosition();
    });
  }

  function readScrollPosition() {
    const root = scroller;
    if (!root) return;
    const wait = quietScrollUntil - performance.now();
    if (wait > 0) {
      if (quietTimer == null)
        quietTimer = setTimeout(() => {
          quietTimer = null;
          readScrollPosition();
        }, wait + 20);
      return;
    }
    // On a visit, the page gone to is the position until the reader scrolls
    // on, whichever is under the middle.
    if (peekSaveHold && Math.abs(scrollOffset() - restedAt) < 2) return;
    // At either end of the strip the edge page is the position (its
    // middle may never reach the viewport's); elsewhere the page under
    // the middle of the viewport, on the strip's axis.
    const offset = horizontal ? Math.abs(root.scrollLeft) : root.scrollTop;
    const extent = horizontal ? root.scrollWidth : root.scrollHeight;
    const span = horizontal ? root.clientWidth : root.clientHeight;
    if (extent > span && offset + span >= extent - 2) {
      settleOn(total - 1);
      return;
    }
    if (extent > span && offset <= 2) {
      settleOn(0);
      return;
    }
    const rootRect = root.getBoundingClientRect();
    const cx = rootRect.left + rootRect.width / 2;
    const cy = rootRect.top + rootRect.height / 2;
    let found = pageIndex;
    for (const [key, el] of Object.entries(pageEls)) {
      const r = el.getBoundingClientRect();
      const hit = horizontal
        ? r.left <= cx && r.right > cx
        : r.top <= cy && r.bottom > cy;
      if (hit) {
        found = Number(key);
        break;
      }
    }
    settleOn(found);
  }

  function settleOn(found: number) {
    if (found === pageIndex) return;
    const wasAtEnd = atEnd;
    pageIndex = found;
    atSavedPlace = false;
    peekSaveHold = false;
    userNavigated = true;
    emitPosition();
    onactivity?.();
    debouncedSave();
    if (atEnd && !wasAtEnd) onatend?.();
  }

  function aspectRatio(page: PageEntry): string {
    return page.width && page.height
      ? `${page.width} / ${page.height}`
      : "2 / 3";
  }

  // ------------------------------------------------------------------ curl

  // The curl turn (single and double): a sheet lifted by its corner and
  // folded over the spine, drawn by PageCurl in a layer over the pages.
  // The layer holds what lies under the sheet and the sheet itself, built
  // from the pages' pictures; the reader's own pages stay as they are
  // beneath it until the turn lands, then the position moves and, once the
  // landed pages have painted, the layer goes.
  //
  // Which sheet turns: on a two-page screen, the later page of the
  // earlier screen (the left page of a manga), hinged at the gutter, its
  // back the first page of the later one. Every two-page screen has two
  // leaves to turn by (see leaves): a page alone lies in one half beside
  // bare paper, a wide page is its two halves. On a one-page screen, the
  // page, hinged at its own spine-side edge, its back the same page seen
  // through the paper.
  let curlHost = $state<HTMLDivElement | null>(null);
  let curl: PageCurl | null = null;
  const curlOn = $derived(pageTurn === "curl" && flow === "paged");
  /** A turn is under way: being prepared, dragged, played or landed. */
  let curlBusy = false;
  /** Turns asked for while one was under way (taps, keys): + forward. */
  let curlQueue = 0;
  /** Bumped by an abort: a turn's pending steps check it and stop. */
  let curlGen = 0;
  let curlDrag: {
    dir: CurlDirection;
    /** Where the finger was when the turn began to move, and where it
     *  first touched (its height picks the corner). */
    x0: number;
    y0: number;
    downY: number;
    t0: number;
    last: { x: number; y: number; t: number };
    ready: boolean;
    released: boolean;
    target: number;
  } | null = null;

  $effect(() => {
    const host = curlHost;
    if (!host) return;
    const c = new PageCurl(host);
    curl = c;
    return () => {
      c.destroy();
      if (curl === c) curl = null;
      abortCurl();
    };
  });

  // A turn under way does not survive the layout it was drawn for.
  $effect(() => {
    void [
      mode,
      pageTurn,
      rtl,
      shift,
      padding,
      containerWidth,
      containerHeight,
      total,
    ];
    untrack(() => {
      if (curlBusy) abortCurl();
    });
  });

  function abortCurl() {
    curlGen++;
    curl?.clear();
    curlDrag = null;
    curlBusy = false;
    curlQueue = 0;
  }

  function reducedMotion(): boolean {
    return (
      typeof matchMedia === "function" &&
      matchMedia("(prefers-reduced-motion: reduce)").matches
    );
  }

  function canTurn(dir: CurlDirection): boolean {
    return dir > 0 ? spreadIndex < spreads.length - 1 : spreadIndex > 0;
  }

  /** A turn asked for by a tap, a key or the chrome: played as a curl when
   *  curling, queued behind one under way (which is hurried to its end).
   *  False: the caller turns at once. */
  function curlStep(dir: CurlDirection): boolean {
    if (!curlOn || !curl || scale !== 1 || reducedMotion()) return false;
    if (curlBusy) {
      if (!curlDrag) {
        curlQueue = Math.max(-2, Math.min(2, curlQueue + dir));
        curl.settle();
      }
      return true;
    }
    void playCurl(dir);
    return true;
  }

  interface CurlPlan {
    target: number;
    sheet: CurlSheet;
    clipToSheet: boolean;
    gutterX: number | null;
    base: HTMLElement;
  }

  function pictureOf(page: PageEntry): HTMLImageElement | null {
    const url = urls[page.index];
    if (!url) return null;
    const img = document.createElement("img");
    img.src = url;
    img.alt = "";
    img.draggable = false;
    return img;
  }

  /** A page filling the sheet, mirrored back when the sheet is drawn in a
   *  mirrored stage. */
  /** What lies in one place of a turn: a page, or one half of a wide
   *  page (a two-page spread scanned as one picture), or bare paper. */
  type Leaf = { page: PageEntry; part: "whole" | "left" | "right" } | null;

  /** A screen's leaves in reading order: on a two-page screen always two
   *  — a pair, a page alone beside bare paper, or the two halves of a
   *  wide page — so that any two screens turn by the curl; on a one-page
   *  screen its page. */
  function leaves(spread: PageEntry[]): Leaf[] {
    const h = halves(spread, twoPage, shift);
    if (twoPage && h.length === 1 && h[0]) {
      const page = h[0];
      // (In a manga the first half read is the right one.)
      return rtl
        ? [
            { page, part: "right" },
            { page, part: "left" },
          ]
        : [
            { page, part: "left" },
            { page, part: "right" },
          ];
    }
    return h.map((page) => page && { page, part: "whole" as const });
  }

  /**
   * A face of a sheet: the whole page, its margin paper, the picture
   * where the reader lays it. `place`: where on the screen the face lies
   * once shown — a half (a page against the gutter, or its half of a
   * wide page) or the whole screen (centred).
   */
  function sheetFace(
    leaf: Leaf,
    flip: boolean,
    paper: string,
    place: "left" | "right" | "center",
  ): HTMLElement {
    const face = document.createElement("div");
    // (A flipped face is flipped back by the mirrored stage or the fold:
    // its own sides are the screen's.)
    Object.assign(face.style, {
      position: "absolute",
      inset: "0",
      overflow: "hidden",
      background: paper,
      transform: flip ? "scaleX(-1)" : "none",
      boxSizing: "border-box",
    });
    const img = leaf && pictureOf(leaf.page);
    if (!img) return face;
    let side: Side = "center";
    let frame: { left: string; width: string };
    if (leaf.part === "whole") {
      // No margin at the gutter: the page lies against it.
      const gutter =
        place === "left" ? "right" : place === "right" ? "left" : null;
      side = gutter ?? "center";
      frame = {
        left: `${gutter === "left" ? 0 : padding}px`,
        width: `calc(100% - ${gutter ? padding : 2 * padding}px)`,
      };
    } else {
      // Its half of the picture laid across the whole screen.
      frame = {
        left: `${leaf.part === "left" ? padding : padding - containerWidth / 2}px`,
        width: `${Math.max(1, containerWidth - 2 * padding)}px`,
      };
    }
    Object.assign(img.style, { objectFit: "contain", objectPosition: side });
    // What is marked on the page turns with it.
    const marks = marksOn(leaf.page);
    const sheets = (["tint", "ink"] as const).map((sheet) =>
      drawMarks(marks, sheet, leaf.page, side),
    );
    for (const el of [img, ...sheets]) {
      if (!el) continue;
      Object.assign(el.style, {
        ...frame,
        position: "absolute",
        top: `${padding}px`,
        height: `${Math.max(1, containerHeight - 2 * padding)}px`,
      });
      face.append(el);
    }
    return face;
  }

  /** The pages under the sheet (left to right), laid out as the reader
   *  lays them: two halves, or one page across the screen. */
  function underLayout(list: Leaf[], paper: string): HTMLElement {
    const root = document.createElement("div");
    Object.assign(root.style, {
      position: "absolute",
      inset: "0",
      background: paper,
    });
    list.forEach((leaf, i) => {
      const half = list.length > 1;
      const slot = document.createElement("div");
      Object.assign(slot.style, {
        position: "absolute",
        top: "0",
        bottom: "0",
        left: half && i === 1 ? "50%" : "0",
        width: half ? "50%" : "100%",
      });
      slot.append(
        sheetFace(
          leaf,
          false,
          paper,
          half ? (i === 0 ? "left" : "right") : "center",
        ),
      );
      root.append(slot);
    });
    return root;
  }

  async function planCurl(dir: CurlDirection): Promise<CurlPlan | null> {
    const target = spreadIndex + dir;
    const earlier = spreads[Math.min(spreadIndex, target)];
    const later = spreads[Math.max(spreadIndex, target)];
    if (!earlier || !later || !container) return null;
    const e = leaves(earlier);
    const l = leaves(later);
    const both = [...earlier, ...later];
    await Promise.all(both.map((p) => loadImage(p)));
    await Promise.race([
      Promise.all(both.map((p) => words?.marksReady(p.index))),
      new Promise((r) => setTimeout(r, 300)),
    ]);
    const paper = getComputedStyle(container).backgroundColor;
    // The sheet's spine is on its right in a manga: the left page turns
    // over the gutter, a page alone over its right edge.
    const mirror = rtl;
    if (twoPage) {
      // Screen half of the turning page: left in a manga.
      const sheetLeaf = e[1];
      // (A page alone where the first of a pair goes, before a wide one:
      // the half that would turn is bare, and nothing turns there.)
      if (!sheetLeaf) return null;
      const left = rtl;
      // The sheet is the page, margin and all: half the screen.
      const rect = {
        left: left ? 0 : containerWidth / 2,
        top: 0,
        width: containerWidth / 2,
        height: containerHeight,
      };
      const place = left ? "left" : "right";
      const under = left ? [l[1], e[0]] : [e[0], l[1]];
      return {
        target,
        sheet: {
          ...rect,
          mirror,
          spread: true,
          front: sheetFace(sheetLeaf, mirror, paper, place),
          // Reflected once by the fold, once more by a mirrored stage: the
          // page on the back comes out the right way round, in the other
          // half.
          back: sheetFace(l[0], !mirror, paper, left ? "right" : "left"),
          seeThrough: false,
          paper,
        },
        clipToSheet: false,
        gutterX: containerWidth / 2,
        base: underLayout(under, paper),
      };
    }
    const sheetLeaf = e[0];
    // The sheet is the page, margin and all: the whole screen.
    const rect = {
      left: 0,
      top: 0,
      width: containerWidth,
      height: containerHeight,
    };
    return {
      target,
      sheet: {
        ...rect,
        mirror,
        spread: false,
        front: sheetFace(sheetLeaf, mirror, paper, "center"),
        back: sheetFace(sheetLeaf, mirror, paper, "center"),
        seeThrough: true,
        paper,
      },
      clipToSheet: true,
      gutterX: null,
      base: underLayout(l, paper),
    };
  }

  /** Mounts a plan once its pictures are decoded, so the layer's first
   *  frame is the pages already on screen, not paper. */
  async function mountPlan(plan: CurlPlan, c: PageCurl) {
    const imgs = [
      ...Array.from(plan.base.querySelectorAll("img")),
      ...Array.from(plan.sheet.front.querySelectorAll("img")),
      ...Array.from(plan.sheet.back.querySelectorAll("img")),
    ];
    await Promise.all(imgs.map((img) => img.decode().catch(() => {})));
    c.base.replaceChildren(plan.base);
    c.setSheet(plan.sheet, plan.clipToSheet, plan.gutterX);
  }

  async function playCurl(dir: CurlDirection) {
    const c = curl;
    if (!c) return;
    const gen = ++curlGen;
    curlBusy = true;
    const plan = await planCurl(dir);
    if (gen !== curlGen) return;
    if (!plan) {
      curlBusy = false;
      goToPage(spreads[spreadIndex + dir][0].index, "user");
      return drainCurl();
    }
    await mountPlan(plan, c);
    if (gen !== curlGen) return;
    c.begin(dir, plan.sheet.height);
    const played = c.play();
    if (curlQueue) c.settle();
    const over = await played;
    if (gen !== curlGen) return;
    await landCurl(over ? plan.target : null, gen);
  }

  async function landCurl(target: number | null, gen: number) {
    if (target != null) {
      const spread = spreads[target];
      if (spread) goToPage(spread[0].index, "user");
      await tick();
      // The layer stays until the landed pages have painted beneath it.
      const imgs = container
        ? Array.from(
            container.querySelectorAll<HTMLImageElement>("[data-page] img"),
          )
        : [];
      await Promise.race([
        Promise.all(imgs.map((img) => img.decode().catch(() => {}))),
        new Promise((r) => setTimeout(r, 300)),
      ]);
      if (gen !== curlGen) return;
    }
    curl?.clear();
    curlBusy = false;
    drainCurl();
  }

  function drainCurl() {
    if (!curlQueue) return;
    const dir = curlQueue > 0 ? 1 : -1;
    curlQueue -= dir;
    if (dir > 0) next();
    else prev();
  }

  /** A horizontal drag on the page begins a turn: towards the spine turns
   *  forward, away from it brings the previous sheet back. */
  function startCurlDrag(dir: CurlDirection, e: PointerEvent, downY: number) {
    const c = curl;
    if (!c) return;
    const gen = ++curlGen;
    curlBusy = true;
    const now = performance.now();
    const drag = {
      dir,
      x0: e.clientX,
      y0: e.clientY,
      downY,
      t0: now,
      last: { x: e.clientX, y: e.clientY, t: now },
      ready: false,
      released: false,
      target: spreadIndex + dir,
    };
    curlDrag = drag;
    void (async () => {
      const plan = await planCurl(dir);
      if (gen !== curlGen) return;
      if (!plan) {
        curlDrag = null;
        curlBusy = false;
        if (drag.released)
          goToPage(spreads[spreadIndex + dir][0].index, "user");
        return;
      }
      await mountPlan(plan, c);
      if (gen !== curlGen) return;
      drag.target = plan.target;
      const down = c.toLocal(drag.x0, drag.downY);
      c.begin(dir, down.y < plan.sheet.height / 2 ? 0 : plan.sheet.height);
      if (drag.released) {
        curlDrag = null;
        const over = await c.play();
        if (gen === curlGen) await landCurl(over ? plan.target : null, gen);
        return;
      }
      const at = c.toLocal(drag.x0, drag.y0);
      c.grab(at.x, at.y, drag.t0);
      const last = c.toLocal(drag.last.x, drag.last.y);
      c.follow(last.x, last.y, drag.last.t);
      drag.ready = true;
    })();
  }

  function followCurlDrag(e: PointerEvent) {
    const drag = curlDrag;
    if (!drag) return;
    drag.last = { x: e.clientX, y: e.clientY, t: performance.now() };
    if (drag.ready && curl) {
      const at = curl.toLocal(e.clientX, e.clientY);
      curl.follow(at.x, at.y, drag.last.t);
    }
  }

  function releaseCurlDrag() {
    const drag = curlDrag;
    if (!drag) return;
    drag.released = true;
    if (!drag.ready || !curl) return; // the turn plays whole once it is ready
    curlDrag = null;
    const gen = curlGen;
    void curl.release().then((over) => {
      if (gen === curlGen) void landCurl(over ? drag.target : null, gen);
    });
  }

  // -------------------------------------------------------------- gestures

  interface PointerPoint {
    x: number;
    y: number;
  }
  const pointers = new Map<number, PointerPoint>();
  let gesture: {
    startX: number;
    startY: number;
    startTx: number;
    startTy: number;
    startScale: number;
    startDist: number;
    moved: boolean;
    startedAt: number;
    pinched: boolean;
    /** Where the finger first touched, in client coordinates. */
    clientY: number;
  } | null = null;
  let lastTap: { at: number; x: number; y: number } | null = null;
  let wheelLockUntil = 0;

  function distance(a: PointerPoint, b: PointerPoint) {
    return Math.hypot(a.x - b.x, a.y - b.y);
  }

  function handlePointerDown(e: PointerEvent) {
    if (e.button !== 0 && e.pointerType === "mouse") return;
    // A sheet under a finger keeps it: a second one does not pinch.
    if (curlDrag || press?.selecting) return;
    if (pointers.size) dropPress();
    else beginPress(e);
    pointers.set(e.pointerId, { x: e.screenX, y: e.screenY });
    (e.currentTarget as HTMLElement).setPointerCapture?.(e.pointerId);
    if (pointers.size === 1) {
      gesture = {
        startX: e.screenX,
        startY: e.screenY,
        startTx: tx,
        startTy: ty,
        startScale: scale,
        startDist: 0,
        moved: false,
        startedAt: performance.now(),
        pinched: false,
        clientY: e.clientY,
      };
    } else if (pointers.size === 2 && gesture) {
      const [a, b] = [...pointers.values()];
      gesture.startDist = distance(a, b);
      gesture.startScale = scale;
      gesture.pinched = true;
    }
  }

  function handlePointerMove(e: PointerEvent) {
    hover(e);
    if (!pointers.has(e.pointerId) || !gesture) return;
    if (movePress(e)) return;
    pointers.set(e.pointerId, { x: e.screenX, y: e.screenY });
    if (pointers.size >= 2) {
      const [a, b] = [...pointers.values()];
      const dist = distance(a, b);
      if (gesture.startDist > 0) {
        const mid = centreRelative(
          (a.x + b.x) / 2 - (e.screenX - e.clientX),
          (a.y + b.y) / 2 - (e.screenY - e.clientY),
        );
        zoomAt((gesture.startScale * dist) / gesture.startDist, mid[0], mid[1]);
      }
      gesture.moved = true;
      return;
    }
    if (curlDrag) {
      followCurlDrag(e);
      return;
    }
    const dx = e.screenX - gesture.startX;
    const dy = e.screenY - gesture.startY;
    if (Math.abs(dx) > MOVE_THRESHOLD || Math.abs(dy) > MOVE_THRESHOLD)
      gesture.moved = true;
    if (
      curlOn &&
      scale === 1 &&
      !curlBusy &&
      gesture.moved &&
      !gesture.pinched &&
      Math.abs(dx) > Math.abs(dy) &&
      !reducedMotion()
    ) {
      // Towards the spine turns forward: leftwards in a book read left to
      // right, rightwards in a manga.
      const dir: CurlDirection = (rtl ? dx > 0 : dx < 0) ? 1 : -1;
      if (canTurn(dir)) {
        startCurlDrag(dir, e, gesture.clientY);
        return;
      }
    }
    if (scale > 1) {
      tx = gesture.startTx + dx;
      ty = gesture.startTy + dy;
      clampPan();
    }
  }

  function handlePointerUp(e: PointerEvent) {
    if (!pointers.has(e.pointerId)) return;
    pointers.delete(e.pointerId);
    if (endPress()) {
      gesture = null;
      return;
    }
    if (curlDrag) {
      gesture = null;
      releaseCurlDrag();
      return;
    }
    if (!gesture) return;
    if (pointers.size > 0) {
      // Fingers leave a pinch one at a time: the one still down pans from
      // where it is now, not from where the first finger landed before
      // the pinch (which made the page jump on its next move).
      const [rest] = [...pointers.values()];
      gesture.startX = rest.x;
      gesture.startY = rest.y;
      gesture.startTx = tx;
      gesture.startTy = ty;
      return;
    }
    const g = gesture;
    gesture = null;
    if (g.pinched) {
      if (scale < 1.05) resetZoom();
      return;
    }
    const dx = e.screenX - g.startX;
    const dy = e.screenY - g.startY;
    if (scale === 1 && g.moved) {
      // A horizontal swipe turns the page; the content follows the finger.
      if (Math.abs(dx) >= SWIPE_THRESHOLD && Math.abs(dx) > Math.abs(dy)) {
        if (dx < 0) goRight();
        else goLeft();
      }
      return;
    }
    if (g.moved) return;
    if (tapText(e)) return;
    // A tap. Two in quick succession toggle the zoom.
    const now = performance.now();
    const [px, py] = centreRelative(e.clientX, e.clientY);
    if (isSecondTap(e)) {
      lastTap = null;
      if (curlBusy) return;
      if (scale > 1) resetZoom();
      else zoomAt(ZOOM_STEP, px, py);
      return;
    }
    lastTap = { at: now, x: e.clientX, y: e.clientY };
    if (scale > 1) {
      ontap?.();
      return;
    }
    const rect = container?.getBoundingClientRect();
    if (!rect) return;
    const x = e.clientX - rect.left;
    if (x < rect.width * TAP_ZONE) goLeft();
    else if (x > rect.width * (1 - TAP_ZONE)) goRight();
    else ontap?.();
  }

  function handlePointerCancel(e: PointerEvent) {
    if (pointers.has(e.pointerId)) endPress();
    pointers.delete(e.pointerId);
    if (pointers.size === 0) gesture = null;
    if (curlDrag && pointers.size === 0) releaseCurlDrag();
  }

  function handleWheel(e: WheelEvent) {
    if (e.ctrlKey || e.metaKey) {
      e.preventDefault();
      const [px, py] = centreRelative(e.clientX, e.clientY);
      zoomAt(scale * (e.deltaY < 0 ? 1.1 : 0.9), px, py);
      return;
    }
    if (scale > 1) {
      e.preventDefault();
      tx -= e.deltaX;
      ty -= e.deltaY;
      clampPan();
      return;
    }
    e.preventDefault();
    const now = performance.now();
    if (now < wheelLockUntil) return;
    if (Math.abs(e.deltaY) < 4 && Math.abs(e.deltaX) < 4) return;
    wheelLockUntil = now + 300;
    const forward =
      Math.abs(e.deltaY) >= Math.abs(e.deltaX) ? e.deltaY > 0 : e.deltaX > 0;
    if (forward) next();
    else prev();
  }

  /** Scroll flow: a tap anywhere toggles the chrome (the wheel and the
   *  finger scroll the pages themselves). */
  let scrollTapStart: PointerPoint | null = null;
  // A mouse drags the strip (touch scrolls it natively); a press that
  // does not move is the chrome tap.
  let drag: {
    x: number;
    y: number;
    left: number;
    top: number;
    moved: boolean;
    /** Recent positions along the scroll axis, for the release velocity. */
    samples: { t: number; pos: number }[];
  } | null = null;
  let dragging = $state(false);
  let flingFrame: number | null = null;

  // A flung strip keeps moving and slows down, like a touch scroll:
  // the release velocity decays by FLING_FRICTION every 16ms.
  const FLING_WINDOW_MS = 100;
  const FLING_FRICTION = 0.95;
  const FLING_MIN_VELOCITY = 0.05; // px/ms

  function stopFling() {
    if (flingFrame != null) cancelAnimationFrame(flingFrame);
    flingFrame = null;
  }

  function fling(velocity: number) {
    stopFling();
    if (Math.abs(velocity) < FLING_MIN_VELOCITY || !scroller) return;
    const el = scroller;
    let v = velocity;
    let last = performance.now();
    const step = (now: number) => {
      flingFrame = null;
      const dt = Math.min(64, now - last);
      last = now;
      const before = horizontal ? el.scrollLeft : el.scrollTop;
      const target = before + v * dt;
      if (horizontal) el.scrollLeft = target;
      else el.scrollTop = target;
      const after = horizontal ? el.scrollLeft : el.scrollTop;
      v *= Math.pow(FLING_FRICTION, dt / 16);
      // Stopped by the strip's end, or slowed to nothing.
      if (after === before || Math.abs(v) < FLING_MIN_VELOCITY) return;
      flingFrame = requestAnimationFrame(step);
    };
    flingFrame = requestAnimationFrame(step);
  }

  function handleScrollPointerDown(e: PointerEvent) {
    if (press?.selecting) return;
    if (e.pointerType !== "mouse" || e.button === 0) beginPress(e);
    scrollTapStart = { x: e.screenX, y: e.screenY };
    if (e.pointerType !== "mouse" || e.button !== 0 || !scroller) return;
    stopFling();
    scroller.setPointerCapture(e.pointerId);
    // (On the text it selects.)
    if (press) return;
    drag = {
      x: e.clientX,
      y: e.clientY,
      left: scroller.scrollLeft,
      top: scroller.scrollTop,
      moved: false,
      samples: [],
    };
  }
  function handleScrollPointerMove(e: PointerEvent) {
    hover(e);
    if (movePress(e)) return;
    if (!drag || !scroller) return;
    const dx = e.clientX - drag.x;
    const dy = e.clientY - drag.y;
    if (!drag.moved && Math.hypot(dx, dy) < MOVE_THRESHOLD) return;
    drag.moved = true;
    dragging = true;
    if (horizontal) scroller.scrollLeft = drag.left - dx;
    else scroller.scrollTop = drag.top - dy;
    const now = performance.now();
    drag.samples.push({ t: now, pos: horizontal ? -dx : -dy });
    while (drag.samples.length > 1 && now - drag.samples[0].t > FLING_WINDOW_MS)
      drag.samples.shift();
  }
  function handleScrollPointerUp(e: PointerEvent) {
    const start = scrollTapStart;
    scrollTapStart = null;
    const moved = drag?.moved ?? false;
    const samples = drag?.samples ?? [];
    drag = null;
    dragging = false;
    if (endPress()) return;
    if (moved) {
      // Velocity over the last FLING_WINDOW_MS of the drag; a hand that
      // paused before letting go has none.
      const first = samples[0];
      const lastSample = samples[samples.length - 1];
      const dt = lastSample && first ? lastSample.t - first.t : 0;
      if (dt > 0 && performance.now() - lastSample.t < FLING_WINDOW_MS)
        fling((lastSample.pos - first.pos) / dt);
      return;
    }
    if (!start) return;
    if (Math.hypot(e.screenX - start.x, e.screenY - start.y) > MOVE_THRESHOLD)
      return;
    if (tapText(e)) return;
    lastTap = { at: performance.now(), x: e.clientX, y: e.clientY };
    ontap?.();
  }
  function handleScrollPointerCancel() {
    endPress();
    scrollTapStart = null;
    drag = null;
    dragging = false;
  }

  /** The horizontal strip takes a plain (vertical) wheel too: down runs
   *  forward in reading order. A trackpad's sideways motion scrolls
   *  natively. */
  function handleStripWheel(e: WheelEvent) {
    stopFling();
    if (!horizontal || !scroller) return;
    if (e.ctrlKey || e.metaKey) return;
    if (Math.abs(e.deltaY) <= Math.abs(e.deltaX)) return;
    e.preventDefault();
    // With `direction: rtl` the strip's scrollLeft runs from 0 at the
    // right end to negative values leftward.
    scroller.scrollLeft += rtl ? -e.deltaY : e.deltaY;
  }

  function handleKey(e: KeyboardEvent) {
    if (e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey) return;
    const target = e.target as HTMLElement | null;
    if (target && /^(input|textarea|select)$/i.test(target.tagName)) return;
    if (target?.isContentEditable) return;
    switch (e.key) {
      case "Escape":
        if (!menu) return;
        words?.dismiss();
        break;
      case "ArrowLeft":
        goLeft();
        break;
      case "ArrowRight":
        goRight();
        break;
      case " ":
      case "PageDown":
        if (continuous) return;
        next();
        break;
      case "PageUp":
        if (continuous) return;
        prev();
        break;
      case "ArrowDown":
        if (continuous) return;
        next();
        break;
      case "ArrowUp":
        if (continuous) return;
        prev();
        break;
      case "Home":
        goToPage(0, "user");
        break;
      case "End":
        goToPage(total - 1, "user");
        break;
      default:
        return;
    }
    e.preventDefault();
  }

  // -------------------------------------------------------------- progress

  function buildProgressSave(trackActivity: boolean): ProgressSave {
    const page = pageAt(pageIndex)!;
    return {
      locator: locatorFromCfi(page.cfi, {
        totalProgression: percentage / 100,
        position: pageIndex + 1,
      }),
      // No text to size; the wire field is required.
      fontSize: 16,
      sectionIndex: page.sectionIndex,
      sectionPage: 1,
      sectionPageCounts: pages.map(() => 1),
      totalPages: total,
      xpointer: null,
      trackActivity,
    };
  }

  function canSave() {
    return started && total > 0 && !restoring;
  }

  async function saveProgress(trackActivity = true) {
    if (canSave() && !atSavedPlace && !peekSaveHold)
      await sendProgress(trackActivity);
  }

  async function sendProgress(trackActivity: boolean) {
    try {
      await sync.saveProgress(bookId, buildProgressSave(trackActivity));
    } catch {
      // the next move or the interval retries
    }
  }

  function debouncedSave() {
    // Kept here as well: the server may not be there to ask next time.
    const page = pageAt(pageIndex);
    if (page) rememberProgress(bookId, page.cfi, percentage);
    if (saveDebounceTimer) clearTimeout(saveDebounceTimer);
    saveDebounceTimer = setTimeout(() => void saveProgress(), SAVE_DEBOUNCE_MS);
  }

  export async function flushProgress(): Promise<void> {
    if (saveDebounceTimer) clearTimeout(saveDebounceTimer);
    if (canSave() && !peekSaveHold) await sendProgress(false);
  }

  function handleBeforeUnload() {
    if (!canSave() || atSavedPlace || peekSaveHold) return;
    sync.saveProgressBeacon(bookId, buildProgressSave(false));
  }

  async function loadSaved(): Promise<{
    cfi: string | null;
    percentage: number | null;
    devicePosition: ProgressState["devicePosition"];
    /** Only the copy kept here: whether it was ever saved is not known. */
    unconfirmed?: boolean;
  } | null> {
    try {
      const state = await sync.getProgress(bookId);
      if (!state) return null;
      const totalProgression = state.locator?.locations.totalProgression;
      return {
        cfi: state.locator ? cfiOfLocator(state.locator) : null,
        percentage: totalProgression == null ? null : totalProgression * 100,
        devicePosition: state.devicePosition,
      };
    } catch {
      // The server could not be asked (opened without a connection): the
      // copy kept on this device, as the text reader does.
      const kept = recallProgress(bookId);
      return (
        kept && {
          cfi: kept.cfi,
          percentage: kept.percentage,
          devicePosition: null,
          unconfirmed: true,
        }
      );
    }
  }

  // -------------------------------------------------------------- lifecycle

  onMount(async () => {
    const el = container;
    if (!el) return;
    const ro = new ResizeObserver(() => {
      containerWidth = el.clientWidth;
      containerHeight = el.clientHeight;
    });
    ro.observe(el);
    resizeObserver = ro;
    containerWidth = el.clientWidth;
    containerHeight = el.clientHeight;
    cache = pdf
      ? new PdfPageImages(loader, pdf, roomForPath, handlePictureChange)
      : new PageImageCache(loader, 32);
    try {
      const [list, saved] = await Promise.all([
        prepared ?? readPages(book, loader),
        loadSaved(),
        // (A PDF that cannot be read at all is said here, not page by page.)
        cache instanceof PdfPageImages && cache.open(),
      ]);
      if (destroyed) return;
      if (!list.length) throw new Error("The book has no pages");
      pages = list;
      tocEntries = flattenToc(book, book.toc);
      ontoc?.(book.toc ?? []);
      ondirection?.(rtl, false);
      onticks?.([]);
      // Open at the saved page: the explicit target, else the saved CFI,
      // else (the file was rewritten since) the stored percentage, else
      // the first page.
      restoring = true;
      let target: number | null = null;
      const savedPage = saved?.cfi ? pageForCfi(saved.cfi) : null;
      const visiting = initialCfi ? pageForCfi(initialCfi) : null;
      let opensAtSaved = false;
      if (visiting != null) {
        target = visiting;
        if (saved?.cfi) {
          const share = saved.percentage ?? 0;
          startPeek(
            savedPage ?? pageFromPercent(share, list.length),
            saved.percentage ?? pagePercent(savedPage ?? 0, list.length),
          );
          opensAtSaved = savedPage != null && !saved.unconfirmed;
        }
      } else if (savedPage != null) {
        target = savedPage;
        opensAtSaved = !saved!.unconfirmed;
      }
      if (target == null && saved?.percentage != null) {
        target = pageFromPercent(saved.percentage, list.length);
        if (saved.cfi) onrestorefallback?.(saved.percentage);
      }
      const devicePos = saved?.devicePosition;
      if (!initialCfi && typeof devicePos?.percentage === "number") {
        kosyncMarker = {
          percentage: devicePos.percentage,
          device: devicePos.device ?? null,
          sectionIndex: devicePos.sectionIndex ?? null,
          xpointer: devicePos.xpointer ?? null,
        };
        kosyncAutoJump = !saved?.cfi;
      }
      started = true;
      goToPage(target ?? 0, "restore");
      atSavedPlace = opensAtSaved;
      restoring = false;
      await tick();
      await Promise.all(current.map((p) => loadImage(p)));
      if (destroyed) return;
      if (continuous) scrollToPage(pageIndex);
      if (visiting != null) void reveal(initialCfi!);
      onready?.();
      progressTimer = setInterval(
        () => void saveProgress(false),
        PROGRESS_SAVE_INTERVAL_MS,
      );
      window.addEventListener("beforeunload", handleBeforeUnload);
      void resolveKosyncMarker();
      void words?.start();
      // Debug handle — the only way e2e probes and a device Web Inspector
      // reach the pager (same convention as __beepubReaderNG.core).
      (window as unknown as { __beepubReaderNG?: unknown }).__beepubReaderNG = {
        pager: {
          get page() {
            return pageIndex;
          },
          get total() {
            return total;
          },
          get shown() {
            return shown.flatMap((p) => (p ? [p.index] : []));
          },
          get twoPage() {
            return twoPage;
          },
          get shift() {
            return shift;
          },
          get padding() {
            return padding;
          },
          get mode() {
            return mode;
          },
          get flow() {
            return flow;
          },
          get rtl() {
            return rtl;
          },
          get scale() {
            return scale;
          },
          get pan() {
            return [tx, ty];
          },
          get cfi() {
            return getCurrentCfi();
          },
          get loaded() {
            return current.every((p) => !!urls[p.index]);
          },
          get pageTurn() {
            return pageTurn;
          },
          /** The curl turn on screen: its progress 0..1, or null. */
          get curl() {
            return curl?.progress ?? null;
          },
          goTo: (index: number) => goToPage(index, "user"),
          next,
          prev,
        },
      };
    } catch (e) {
      console.error(e);
      onerror?.(e instanceof Error ? e : new Error(String(e)));
    }
  });

  // A forced direction flips the tap zones and the scrubber.
  $effect(() => {
    if (started) ondirection?.(rtl, false);
  });

  // Switching into, or between, the scroll flows lands on the current
  // page. The mode is the dependency (vertical → horizontal keeps
  // `continuous` true); the page is taken now, before the relayout's
  // own scroll event can read the strip's new origin as page one, and
  // that event is held quiet until the strip has been scrolled to it.
  $effect(() => {
    void mode;
    if (!continuous || !started) return;
    const target = untrack(() => pageIndex);
    untrack(() => words?.dismiss());
    quietScrollUntil = performance.now() + 600;
    void tick().then(() => scrollToPage(target));
  });

  onDestroy(() => {
    destroyed = true;
    if (progressTimer) clearInterval(progressTimer);
    if (saveDebounceTimer) clearTimeout(saveDebounceTimer);
    if (scrollFrame != null) cancelAnimationFrame(scrollFrame);
    stopFling();
    dropPress();
    clearTimeout(textTimer);
    words?.destroy();
    if (quietTimer != null) clearTimeout(quietTimer);
    window.removeEventListener("beforeunload", handleBeforeUnload);
    resizeObserver?.disconnect();
    void saveProgress(false);
    cache?.destroy();
    cache = null;
  });
</script>

<svelte:window onkeydown={handleKey} oncopy={handleCopyKey} />

<!-- svelte-ignore a11y_no_static_element_interactions, a11y_click_events_have_key_events -->
<div
  bind:this={container}
  onclick={openAddress}
  class="relative isolate h-full w-full select-none overflow-hidden {darkMode
    ? 'bg-ink-900'
    : 'bg-white'}"
  style="-webkit-touch-callout: none;"
  data-testid="image-pager"
  data-flow={flow}
  oncontextmenu={(e) => {
    // The system's image menu (Save to Photos, Copy…) stays away from a
    // long press: it selects text, or means nothing here (pinch and
    // double tap zoom in place).
    if (press || (e.target as Element | null)?.closest?.("img"))
      e.preventDefault();
  }}
>
  {#if continuous}
    <!-- A continuous strip: vertical (gaps, capped width), webtoon (edge
         to edge, no gaps) or horizontal (fit to height, reading direction
         sets which end it starts from). -->
    <!-- svelte-ignore a11y_no_static_element_interactions -->
    <div
      bind:this={scroller}
      class="strip relative h-full w-full overscroll-contain {horizontal
        ? 'overflow-x-auto overflow-y-hidden'
        : 'overflow-y-auto overflow-x-hidden'}"
      style="direction: {horizontal && rtl ? 'rtl' : 'ltr'}; cursor: {dragging
        ? 'grabbing'
        : (over ?? 'grab')};"
      onscroll={handleScroll}
      onpointerdown={handleScrollPointerDown}
      onpointermove={handleScrollPointerMove}
      onpointerup={handleScrollPointerUp}
      onpointercancel={handleScrollPointerCancel}
      onwheel={handleStripWheel}
    >
      <!-- Keyed on the mode: WebKit keeps a page box's height from the
           horizontal strip (h-full) when its class turns to w-full with
           an aspect ratio, leaving a band under every picture. -->
      {#key mode}
        <div
          class={horizontal
            ? "flex h-full w-max flex-row gap-2"
            : mode === "webtoon"
              ? "flex w-full flex-col"
              : "mx-auto flex w-full flex-col gap-2"}
          style={horizontal
            ? `padding: ${padding}px 0;`
            : `padding: 0 ${padding}px; max-width: ${mode === "webtoon" ? "none" : `${STRIP_WIDTH}px`};`}
        >
          {#each pages as page (page.index)}
            <!-- (A PDF may have a thousand pages: what is far away is left
                 out of the browser's work, its spinner above all.) -->
            <div
              class="relative {horizontal ? 'h-full shrink-0' : 'w-full'}"
              style="aspect-ratio: {aspectRatio(page)}; content-visibility: {pdf
                ? 'auto'
                : 'visible'};"
              data-page={page.index}
              use:registerPage={page.index}
            >
              {#if urls[page.index]}
                <img
                  src={urls[page.index]}
                  alt=""
                  draggable="false"
                  class="block h-full w-full object-contain"
                  onerror={() => handleImageError(page)}
                />
                {#if words}
                  <div
                    use:pageMarks={{
                      page,
                      marks: marksOn(page),
                      sheets: ["tint", "ink"],
                    }}
                  ></div>
                {/if}
              {:else if failed[page.index] || !page.image}
                <div
                  class="flex h-full w-full items-center justify-center text-sm {darkMode
                    ? 'text-ink-500'
                    : 'text-muted-foreground'}"
                >
                  {m.reader_pager_image_failed()}
                </div>
              {:else}
                <div class="flex h-full w-full items-center justify-center">
                  <Spinner class={darkMode ? "border-ink-400" : ""} />
                </div>
              {/if}
            </div>
          {/each}
        </div>
      {/key}
    </div>
  {:else}
    <!-- svelte-ignore a11y_no_static_element_interactions -->
    <div
      class="h-full w-full touch-none"
      style="cursor: {over ??
        (scale > 1
          ? 'grab'
          : 'default')}; -webkit-tap-highlight-color: transparent;"
      onpointerdown={handlePointerDown}
      onpointermove={handlePointerMove}
      onpointerup={handlePointerUp}
      onpointercancel={handlePointerCancel}
      onwheel={handleWheel}
    >
      <div
        class="flex h-full w-full items-center justify-center will-change-transform"
        style="padding: {padding}px; transform: translate({tx}px, {ty}px) scale({scale}); transform-origin: center center;"
      >
        {#each shown as page, i (page?.index ?? `bare-${i}`)}
          {#if !page}
            <!-- The bare half beside a page alone. -->
            <div class="h-full w-1/2"></div>
          {:else}
            <div
              class="flex h-full items-center {shown.length > 1
                ? `w-1/2 ${i === 0 ? 'justify-end' : 'justify-start'}`
                : 'w-full justify-center'}"
              data-page={page.index}
            >
              {#if urls[page.index]}
                <img
                  src={urls[page.index]}
                  alt=""
                  draggable="false"
                  class="block h-full max-h-full w-auto max-w-full object-contain"
                  onerror={() => handleImageError(page)}
                />
              {:else if failed[page.index] || !page.image}
                <div
                  class="flex h-full w-full items-center justify-center text-sm {darkMode
                    ? 'text-ink-500'
                    : 'text-muted-foreground'}"
                >
                  {m.reader_pager_image_failed()}
                </div>
              {:else}
                <div class="flex h-full w-full items-center justify-center">
                  <Spinner class={darkMode ? "border-ink-400" : ""} />
                </div>
              {/if}
            </div>
          {/if}
        {/each}
      </div>
    </div>
    {#if pdf}
      <div
        bind:this={detailHost}
        class="pointer-events-none absolute inset-0"
        data-testid="pager-detail"
      ></div>
    {/if}
    <!-- What is marked on the pages, over the sharp layer too, and laid
         out and moved as the pages are. -->
    {#each ["tint", "ink"] as const as sheet (sheet)}
      {#if shownMarks.flat().some((mark) => sheetOf(mark) === sheet)}
        <div
          class="pointer-events-none absolute inset-0 flex"
          style="padding: {padding}px; transform: translate({tx}px, {ty}px) scale({scale}); mix-blend-mode: {sheet ===
          'tint'
            ? 'multiply'
            : 'normal'};"
        >
          {#each shown as page, i (page?.index ?? `bare-${i}`)}
            <div
              class="relative h-full {shown.length > 1 ? 'w-1/2' : 'w-full'}"
            >
              {#if page}
                <div
                  use:pageMarks={{
                    page,
                    marks: shownMarks[i],
                    sheets: [sheet],
                  }}
                ></div>
              {/if}
            </div>
          {/each}
        </div>
      {/if}
    {/each}
    <!-- The curl turn's layer: the pages under the sheet and the sheet
         itself, drawn by PageCurl; hidden between turns. -->
    <div
      bind:this={curlHost}
      class="pointer-events-none absolute inset-0 overflow-hidden"
      data-testid="pager-curl"
      hidden
    ></div>
  {/if}
  {#if menu && words}
    <div
      bind:this={menuEl}
      data-testid="highlight-menu"
      class="absolute z-20 transform -translate-x-1/2 -translate-y-full"
      style="left: {menuAt.x}px; top: {menuAt.y}px;"
    >
      <HighlightMenu
        hasExisting={!!menu.existing}
        activeRaw={menu.existing?.color ?? words.highlights.lastRaw}
        {offline}
        onhighlight={handleHighlight}
        onrestyle={handleRestyle}
        onnote={handleNote}
        onremove={handleRemoveHighlight}
        oncopy={handleCopy}
        onshare={handleShare}
        oncompanion={oncompanion ? handleCompanion : undefined}
      />
    </div>
  {/if}
  {#if words?.highlights.noted}
    <HighlightNoteEditor
      note={words.highlights.noted.note ?? ""}
      text={words.highlights.noted.text}
      {darkMode}
      onsave={(note) => words.highlights.saveNote(note)}
      onclose={() => (words.highlights.noted = null)}
    />
  {/if}
</div>

<style>
  /* The strip scrolls without a bar: the chrome's scrubber is the
     position, and a horizontal bar under a manga page is noise. */
  .strip {
    scrollbar-width: none;
  }
  .strip::-webkit-scrollbar {
    display: none;
  }
</style>
