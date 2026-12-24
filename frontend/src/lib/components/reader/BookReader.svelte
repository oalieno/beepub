<script lang="ts">
  import {
    recallProgress,
    rememberProgress,
  } from "#lib/reader/progress-cache.ts";
  /**
   * BookReader — the thinnest Svelte container around ReaderCore. Mounts
   * the paginator into a full-size div, feeds it theme CSS and layout
   * parameters, forwards relocations, and owns the gesture layer: tap
   * zones, swipe, the page-turn mode, text selection with its menu, the
   * saved highlights drawn on the section overlayer, and reading progress
   * (restore, weight-interpolated percentage, saves, peek, the kosync
   * marker). Sidebars and the rest of the chrome live in the page.
   *
   * Must sit inside the reader root div: .reader-light / .reader-dark
   * scope the theme tokens the chrome around it uses.
   */
  import { onDestroy, onMount, tick, untrack } from "svelte";
  import type {
    Book,
    LayoutParams,
    NavInput,
    NavTarget,
    PageTurnMode,
    ReaderCore,
    Relocation,
    TocItem,
    WritingMode,
  } from "#lib/reader/core.ts";
  import { AnnotationLayer, type Annotation } from "#lib/reader/annotations.ts";
  import type { BookLoader } from "#lib/reader/loaders/index.ts";
  import { verifyAnchors } from "#lib/reader/anchor.ts";
  import { isSectionLoadError } from "#lib/reader/load-error.ts";
  import { unwrapBoundaries, wholeText } from "#lib/reader/tcy.ts";
  import {
    activeTocEntry,
    flattenToc,
    tocLabelForSection,
    type TocEntry,
  } from "#lib/reader/toc.ts";
  import {
    cfiOf as cfiOfLocator,
    locatorFromCfi,
  } from "#lib/reading/locator.ts";
  import {
    densePageCounts,
    percentFromPosition,
    positionFromPercent,
    sectionTickPercents,
    usableWeights,
  } from "#lib/reading/progress.ts";
  import type { BookSource } from "#lib/reading/source.ts";
  import type {
    ProgressSave,
    ProgressState,
    SyncBackend,
  } from "#lib/reading/sync.ts";
  import { booksApi } from "#lib/api/books.ts";
  import type { HighlightOut, IllustrationOut } from "#lib/types.ts";
  import { toastStore } from "#lib/stores/toast.ts";
  import * as m from "#lib/paraglide/messages.js";
  import type { SearchResult } from "./search";
  import Spinner from "#lib/components/Spinner.svelte";
  import FootnotePopup from "./FootnotePopup.svelte";
  import HighlightMenu from "./HighlightMenu.svelte";
  import HighlightNoteEditor from "./HighlightNoteEditor.svelte";
  import ImageViewer from "./ImageViewer.svelte";
  import { sectionIndexFromCfi } from "./highlight-anchor";
  import {
    parseKosyncXpointer,
    resolveXpointerRange,
    xpointerFromRange,
  } from "./kosync-xpointer";
  import {
    HIGHLIGHT_COLORS,
    HIGHLIGHT_LINE_COLORS,
    parseHighlightColor,
  } from "./highlight-style";
  import { blockScripts, setupIOSTouchSelection } from "./ios-touch-selection";
  import {
    DEFAULT_READER_FONT,
    faceOf,
    LEAD_FONTS,
    leadBookFonts,
    quoteFaces,
    routeLegacyMing,
    type ReaderFont,
  } from "#lib/reader/fonts.ts";
  import { LATIN_MARK, markLatinText } from "#lib/reader/latin.ts";
  import { isIOSDevice, setupSwipeNavigation } from "./touch-navigation";
  import { snapRangeToWordBounds } from "./word-snap";

  let {
    bookId,
    source,
    sync,
    initialCfi = null,
    fontFamily = DEFAULT_READER_FONT,
    fontSize = 16,
    lineHeight = 1.8,
    darkMode = false,
    marginX = 32,
    marginY = 32,
    letterSpacing = 0,
    pageTurn = "fade",
    writingMode = "auto",
    fullPage = false,
    sectionWeights = null,
    showAi = false,
    aiBookId = null,
    offline = false,
    claim,
    onbook,
    onready,
    onerror,
    onrelocate,
    ontap,
    ontoc,
    onchapter,
    onhighlightschange,
    onbrokenhighlights,
    onshare,
    oncompanion,
    onprogress,
    onactivity,
    onticks,
    ondirection,
    onscrolled,
    onwritingmodeoffer,
    onfixedlayout,
    onlanguage,
    onkosyncposition,
    onrestorefallback,
    onpeekchange,
    onatend,
    onbookend,
    onillustrate,
    onillustrationschange,
    onillustrationclick,
    onloadfailure,
    onunavailable,
  }: {
    bookId: string;
    source: BookSource;
    /** Where the user's progress and highlights live. */
    sync: SyncBackend;
    /** Explicit jump target (a highlight from the detail page): a visit
     *  that keeps the saved position and offers the way back. */
    initialCfi?: string | null;
    fontFamily?: ReaderFont;
    fontSize?: number;
    lineHeight?: number;
    darkMode?: boolean;
    /** Screen-space gutters, px: left/right and top/bottom between the
     *  reader's edge and the text. Which one is the engine's inline
     *  padding and which its block margin depends on the section's
     *  writing mode; that mapping lives here, not in the caller. */
    marginX?: number;
    marginY?: number;
    /** Body letter-spacing, px (applies to vertical text too). */
    letterSpacing?: number;
    pageTurn?: PageTurnMode;
    /** This book's writing direction: its own, or forced horizontal /
     *  vertical. A change lays the page out again at the same place. */
    writingMode?: WritingMode;
    /** The text fills the window instead of keeping to a measure. */
    fullPage?: boolean;
    /** AI actions in the selection menu (BeePub-server books only). */
    showAi?: boolean;
    /** Server identity for the AI illustrations (the book's own id, or
     *  the linked id of a local copy); null leaves them off. */
    aiBookId?: string | null;
    offline?: boolean;
    /** Called with the parsed book before anything renders. Return true
     *  to take the book over — a pre-paginated image book goes to the
     *  image pager — and the reader stops here, handing over its loader. */
    claim?: (book: Book, loader: BookLoader) => boolean | Promise<boolean>;
    onbook?: (book: Book) => void;
    /** First section rendered. */
    onready?: () => void;
    onerror?: (error: Error) => void;
    onrelocate?: (location: Relocation) => void;
    /** A plain tap on the page (no selection, no menu) — the chrome toggle. */
    ontap?: () => void;
    /** The book's table of contents, once parsed. */
    ontoc?: (toc: TocItem[]) => void;
    /** The TOC entry the visible page is under changed (both null before
     *  the first entry or in a book without a TOC). */
    onchapter?: (detail: { href: string | null; label: string | null }) => void;
    onhighlightschange?: (highlights: HighlightOut[]) => void;
    /** Highlights whose anchor no longer resolves and could not be healed. */
    onbrokenhighlights?: (ids: string[]) => void;
    onshare?: (highlight: HighlightOut) => void;
    /** "Ask about this" on a selection or a saved highlight. */
    oncompanion?: (detail: { cfiRange: string; text: string }) => void;
    /** Per-spine-section text sizes for weight-interpolated progress; null
     *  falls back to uniform section weights. See $lib/reading/progress. */
    sectionWeights?: number[] | null;
    onprogress?: (detail: { cfi: string; percentage: number | null }) => void;
    /** A user-driven page move — the signal the ledger ticks on for books
     *  whose saves carry no track_activity. */
    onactivity?: () => void;
    /** Section-start percents for scrubber chapter ticks; [] when the
     *  spine is per-page (comics) and ticks would be noise. */
    onticks?: (ticks: number[]) => void;
    /** Whether the book advances leftward (its declared page progression,
     *  else the section on screen), and whether that section is vertical
     *  text. Fires on every section load. */
    ondirection?: (rtl: boolean, vertical: boolean) => void;
    /** Whether the book is shown as one scrolled strip (the "scroll"
     *  page-turn mode, for a book that can be) rather than in pages: the
     *  chrome offers nothing that turns a page then. */
    onscrolled?: (scrolled: boolean) => void;
    /** Whether a writing-direction choice makes sense for this book (a
     *  CJK text book). Fires on every section load. */
    onwritingmodeoffer?: (offered: boolean) => void;
    /** Whether the book is fixed-layout, set text read reflowed: it turns
     *  by a fade, never a slide, a curl or the scroll. Fires on every
     *  section load. */
    onfixedlayout?: (fixed: boolean) => void;
    /** The language the book says it is in, once it is open. */
    onlanguage?: (language: string | null) => void;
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
    /** The saved CFI no longer resolved; the reader resumed near the
     *  stored percentage instead. */
    onrestorefallback?: (percentage: number) => void;
    onpeekchange?: (peek: { percentage: number | null } | null) => void;
    /** The last page of the last section came on screen. */
    onatend?: () => void;
    /** A forward move on the last page — the book is over. */
    onbookend?: () => void;
    /** "Illustrate" on a selection or a saved highlight. */
    onillustrate?: (detail: { cfiRange: string; text: string }) => void;
    onillustrationschange?: (illustrations: IllustrationOut[]) => void;
    /** A completed illustration's marker was tapped. */
    onillustrationclick?: (illustration: IllustrationOut) => void;
    /** A chapter the reader asked for could not be loaded (true; said
     *  again for every attempt that fails) — they are still where they
     *  were, and `retryLoad()` asks again — or that is over (false: they
     *  moved on, retried, or it was dismissed). */
    onloadfailure?: (failed: boolean) => void;
    /** The TOC hrefs whose chapter cannot be shown right now: the book
     *  is streamed, the connection is gone and the chapter's document is
     *  not in memory. Empty otherwise. Kept current. */
    onunavailable?: (hrefs: string[]) => void;
  } = $props();

  let wrapper: HTMLDivElement;
  let container: HTMLDivElement;
  let core: ReaderCore | null = $state(null);
  let destroyed = false;

  // Apple ships no Traditional-Chinese font that rotates punctuation in
  // vertical writing; these ~4KB Noto CJK TC subsets hold only the
  // rotation-class punctuation and its vert forms (rebuild:
  // scripts/build-vpunct-fonts.py). Inert
  // until a font-family list names them — the themed stacks lead with them.
  const VPUNCT_SERIF = "BeePub VPunct Serif";
  const VPUNCT_SANS = "BeePub VPunct Sans";
  const VPUNCT_RANGE =
    "U+2015, U+2026, U+3008-3011, U+3014-301F, U+FF08-FF09, U+FF3B, U+FF3D, U+FF5B, U+FF5D, U+FF5E";
  const SERIF_FONTS = `"Noto Serif CJK TC", "Source Han Serif TC", "Songti TC", "Songti SC", Georgia, "Times New Roman", serif`;
  const SANS_FONTS = `"Noto Sans CJK TC", "Source Han Sans TC", "PingFang TC", "PingFang SC", "Microsoft JhengHei", "Microsoft YaHei", system-ui, sans-serif`;

  /** The body's font list: the punctuation face, the chosen typeface
   *  (when the app serves one), the device's fonts of its kind, then the
   *  device's own — which is what shows until the typeface's slices have
   *  arrived, and for good where they cannot be fetched. */
  function fontStack(): string {
    return `var(${LEAD_FONTS}), ${faceOf(fontFamily).serif ? SERIF_FONTS : SANS_FONTS}`;
  }

  /** The head of that list — also what leads the lists the book itself
   *  declares (leadBookFonts). */
  function leadFonts(): string {
    const face = faceOf(fontFamily);
    return [
      `"${face.serif ? VPUNCT_SERIF : VPUNCT_SANS}"`,
      ...(face.family ? [`"${face.family}"`] : []),
      ...face.kin.map((name) => `"${name}"`),
    ].join(", ");
  }

  function fontFaceCss(): string {
    // Absolute URLs: section documents are blob: URLs, so a relative path
    // would resolve against nothing.
    const fonts = window.location.origin + "/fonts";
    // The chosen typeface's stylesheet, by URL (an @import comes before
    // every other rule): its slices are found beside it.
    const sheet = faceOf(fontFamily).sheet;
    const typeface = sheet
      ? `@import url("${new URL(sheet, window.location.href).href}");\n`
      : "";
    return `${typeface}@font-face {
  font-family: "${VPUNCT_SERIF}";
  src: url("${fonts}/beepub-vpunct-serif.woff2") format("woff2");
  unicode-range: ${VPUNCT_RANGE};
}
@font-face {
  font-family: "${VPUNCT_SANS}";
  src: url("${fonts}/beepub-vpunct-sans.woff2") format("woff2");
  unicode-range: ${VPUNCT_RANGE};
}
${quoteFaces(fonts)}`;
  }

  // The page's own colours (the themed body below; the slide's two
  // sheets are backed with the same).
  const PAGE_LIGHT = "#ffffff";
  const PAGE_DARK = "#171310";

  function selectionTint() {
    return darkMode
      ? { rgb: "245, 158, 11", opacity: 0.4 }
      : { rgb: "196, 146, 74", opacity: 0.3 };
  }

  // The reader theme as plain CSS. Sizing the root too
  // makes rem-based book rules follow the setting while the book's own
  // em/% hierarchy is preserved.
  function themeCss(): string {
    const dark = darkMode;
    const tint = selectionTint();
    const darkOverrides = dark
      ? `p, div, span, li, ul, ol, dl, dt, dd, table, tr, td, th, caption, h1, h2, h3, h4, h5, h6, blockquote, pre, code, section, article, aside, figure, figcaption, small, em, strong, b, i, u { color: inherit; }
a { color: #d8a558; }`
      : "";
    const quotes = faceOf(fontFamily).quotes;
    const latin = quotes
      ? `html[${LATIN_MARK}] { ${LEAD_FONTS}: "${quotes}", ${leadFonts()}; }\n`
      : "";
    return `html { font-size: ${fontSize}px !important; ${LEAD_FONTS}: ${leadFonts()}; }
${latin}body {
  font-family: ${fontStack()};
  font-size: ${fontSize}px !important;
  line-height: ${lineHeight};
  letter-spacing: ${letterSpacing}px;
  -webkit-text-size-adjust: 100%;
  text-size-adjust: 100%;
  color: ${dark ? "#ece5da" : "#1a1a1a"};
  background: ${dark ? PAGE_DARK : PAGE_LIGHT};
}
${darkOverrides}
::selection { background: rgba(${tint.rgb}, ${tint.opacity}); }`;
  }

  function styles(): [string, string] {
    return [fontFaceCss(), themeCss()];
  }

  // Book CSS that sets font-family on elements (`p { font-family: serif }`
  // is common) bypasses the themed body stack, so those elements never
  // consult the punctuation face. In vertical sections, prepend it to such
  // elements' own stack via inline style — inline wins at any specificity
  // while the book's declared fonts stay intact behind it. Elements that
  // merely inherit are left alone; they already follow the body stack.
  function pinVerticalPunctuation(doc: Document) {
    const win = doc.defaultView;
    if (!win || !doc.body) return;
    const punctFamily = faceOf(fontFamily).serif ? VPUNCT_SERIF : VPUNCT_SANS;
    const pin = (el: Element, parentFonts: string) => {
      for (const child of Array.from(el.children)) {
        const fonts = win.getComputedStyle(child).fontFamily || "";
        if (
          fonts &&
          fonts !== parentFonts &&
          !fonts.includes("BeePub VPunct") &&
          child instanceof win.HTMLElement
        ) {
          child.style.fontFamily = `"${punctFamily}", ${fonts}`;
        }
        pin(child, fonts);
      }
    };
    pin(doc.body, win.getComputedStyle(doc.body).fontFamily || "");
  }

  // ------------------------------------------------------------ layout

  // BeePub reads single-column; the text measure caps at 720px like the
  // paginator's own default. Neither is a user setting.
  const MAX_INLINE_SIZE = 720;
  const MAX_COLUMN_COUNT = 1;
  // Vertical text is measured in characters, as its books are set: a
  // line of at most 40, a page of at most 28 lines. 720px made lines of
  // some 25 characters with half a tall screen empty above and below,
  // and the paginator's 1440px block limit a strip rather than a page.
  const VERTICAL_LINE_CHARS = 40;
  const VERTICAL_PAGE_LINES = 28;

  // The current section's writing mode. The paginator's gap is inline
  // padding and its margin the block outer margin, and (vendored) its
  // grid follows the writing mode — so the screen-space gutters swap
  // roles between horizontal and vertical sections.
  let vertical = $state(false);

  // Larger than any window: no limit.
  const UNBOUNDED = 100000;

  function layoutFor(isVertical: boolean): LayoutParams {
    if (fullPage) {
      return {
        gap: isVertical ? marginY : marginX,
        margin: isVertical ? marginX : marginY,
        maxInlineSize: UNBOUNDED,
        maxBlockSize: UNBOUNDED,
        maxColumnCount: MAX_COLUMN_COUNT,
      };
    }
    if (!isVertical) {
      return {
        gap: marginX,
        margin: marginY,
        maxInlineSize: MAX_INLINE_SIZE,
        // The paginator's own default.
        maxBlockSize: 1440,
        maxColumnCount: MAX_COLUMN_COUNT,
      };
    }
    return {
      gap: marginY,
      margin: marginX,
      // The paginator takes the gap out of the inline size it is given.
      maxInlineSize: Math.round(
        VERTICAL_LINE_CHARS * (fontSize + letterSpacing) + marginY,
      ),
      maxBlockSize: Math.round(VERTICAL_PAGE_LINES * fontSize * lineHeight),
      maxColumnCount: MAX_COLUMN_COUNT,
    };
  }

  /** Declare the layout for the current writing mode. Only changed
   *  attributes are written, so re-pushing the same layout is free. */
  function pushLayout(c: ReaderCore | null = core) {
    c?.setLayout(layoutFor(vertical));
    // The scroll strip sets every chapter one way and lays it out
    // itself: the margins as the reader names them, and both measures.
    c?.setStripLayout({
      marginX,
      marginY,
      measure: fullPage ? UNBOUNDED : MAX_INLINE_SIZE,
      verticalMeasure: fullPage
        ? UNBOUNDED
        : Math.round(VERTICAL_LINE_CHARS * (fontSize + letterSpacing)),
    });
    // The slide's ghosts (the renderings of the pages a turn away) each
    // get the layout for their own section's writing mode — a horizontal
    // plate beside pages written the other way, in a book that keeps its
    // sections' own modes. (A CJK book has one mode throughout, so its
    // ghosts all get the live page's layout.)
    c?.setGhostLayout(layoutFor);
  }

  // ------------------------------------------------------ writing mode

  // The place a writing-mode switch was made from. Each layout reports
  // the start of its own page, which lies at or before the place asked
  // for — so switching back and forth from what the last layout reported
  // would walk the reader backwards a little every time. Until the reader
  // moves, every switch re-derives its page from this one place.
  let writingModeAnchor: string | null = null;
  let switchingWritingMode = false;

  async function switchWritingMode(c: ReaderCore, mode: WritingMode) {
    const anchor = writingModeAnchor ?? currentCfi;
    dismissMenu();
    showFootnote = false;
    // Like a restore: the reader has not moved, so nothing is saved and
    // no activity is credited. The stored position stays valid — a CFI
    // names text, not a page of either layout.
    restoringProgress = true;
    switchingWritingMode = true;
    const counts = sectionPageCounts;
    // Page counts belong to the layout they were measured in.
    sectionPageCounts = [];
    try {
      if (await c.setWritingMode(mode, anchor || undefined)) {
        writingModeAnchor = anchor || null;
      } else {
        sectionPageCounts = counts;
      }
    } catch (e) {
      console.error(e);
    } finally {
      restoringProgress = false;
      switchingWritingMode = false;
    }
  }

  // ------------------------------------------------------------ paging

  // Every forward move funnels through goNext so the last page's turn
  // reports the end of the book instead of doing nothing.
  function goNext() {
    const c = core;
    if (!c) return;
    dismissMenu();
    showFootnote = false;
    if (isAtEnd) {
      onbookend?.();
      return;
    }
    void c.next();
  }

  function goPrev() {
    const c = core;
    if (!c) return;
    dismissMenu();
    showFootnote = false;
    void c.prev();
  }

  function turn(side: "left" | "right") {
    const c = core;
    if (!c) return;
    // A leftward strip advances leftward, whatever the book declares.
    const leftward = c.strip?.vertical || c.advancesLeftward();
    const forward = (side === "right") !== leftward;
    if (forward) goNext();
    else goPrev();
  }

  // Tap zones: the left and right quarters of the reader turn the page,
  // the middle is the chrome tap. Decided in the section document from the
  // tap's own click, so they are independent of the page margins (a zero
  // margin used to leave nothing to tap) and never block long-press
  // selection at the edges — the state machine already tells a tap from a
  // hold. Links and saved highlights in a zone still win. The margins
  // around the document answer the same way (handleMarginClick).
  const TAP_ZONE = 0.25;

  function tapZone(
    clientX: number,
    frame: Element | null,
  ): "left" | "right" | "middle" {
    // A scrolled book has no pages to turn: a tap anywhere is the
    // chrome tap.
    if (core?.scrolled) return "middle";
    const wr = wrapper.getBoundingClientRect();
    const frameLeft = frame?.getBoundingClientRect().left ?? wr.left;
    const x = clientX + frameLeft - wr.left;
    if (x < wr.width * TAP_ZONE) return "left";
    if (x > wr.width * (1 - TAP_ZONE)) return "right";
    return "middle";
  }

  /** A tap on the reader outside the section document — the page margins
   *  the paginator keeps around it, the space beside a capped measure. A
   *  click inside the document never bubbles out of its frame, so the two
   *  paths don't meet; this one follows the same order: put a selection
   *  or its menu away, else act on the zone. */
  function handleMarginClick(e: MouseEvent) {
    if (!core || !container.contains(e.target as Node | null)) return;
    const now = Date.now();
    if (now - menuShownAt < 500 || now - menuDismissedAt < 700) return;
    if (now - imageZoomAt < 700) return;
    // (Every rendered section: the scroll strip has several, and the
    // selection may be in any of them.)
    const docs = core.getContents().map((content) => content.doc);
    const selecting = docs.some(
      (doc) => doc.defaultView && hasLiveSelection(doc.defaultView),
    );
    if (showMenu || selectedRange || selecting) {
      dismissMenu();
      for (const doc of docs) clearSelectionIn(doc);
      return;
    }
    if (onCoveredTarget(e)) return;
    const wr = wrapper.getBoundingClientRect();
    const x = e.clientX - wr.left;
    // (A scrolled book has no pages to turn.)
    if (core.scrolled) ontap?.();
    else if (x < wr.width * TAP_ZONE) turn("left");
    else if (x > wr.width * (1 - TAP_ZONE)) turn("right");
    else ontap?.();
  }

  /** Just after a slide the page on screen is still a ghost's, which
   *  takes no touches: the tap lands here. One on a link or a saved mark
   *  of that page was not meant for a tap zone — it turns nothing, and
   *  the live page is brought up at once so the next tap reaches it. */
  function onCoveredTarget(e: MouseEvent): boolean {
    const cover = core?.cover;
    const doc = cover?.getContents()[0]?.doc;
    const frame = doc?.defaultView?.frameElement?.getBoundingClientRect();
    if (!core || !cover || !doc || !frame) return false;
    const x = e.clientX - frame.left;
    const y = e.clientY - frame.top;
    const link = doc.elementFromPoint(x, y)?.closest?.("a[href]");
    if (!link && !layer?.hitTest(x, y, cover)) return false;
    void core.settle();
    return true;
  }

  function handleKey(e: KeyboardEvent) {
    const c = core;
    if (!c || e.metaKey || e.ctrlKey || e.altKey) return;
    const t = e.target as HTMLElement | null;
    if (
      t &&
      (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.isContentEditable)
    )
      return;
    // The overlays own Escape through window listeners, which a key
    // pressed while the section document has focus never reaches: put
    // the topmost one away from here for that path.
    if (e.key === "Escape") {
      if (e.view === window) return;
      if (zoomImageSrc) zoomImageSrc = null;
      else if (showFootnote) showFootnote = false;
      else if (showMenu) dismissMenu();
      else return;
      e.preventDefault();
      return;
    }
    // A footnote is on top of the page: the first paging key puts it
    // away instead of turning under it.
    if (showFootnote) {
      e.preventDefault();
      showFootnote = false;
      return;
    }
    switch (e.key) {
      case "ArrowLeft":
        e.preventDefault();
        turn("left");
        break;
      case "ArrowRight":
        e.preventDefault();
        turn("right");
        break;
      case "ArrowUp":
      case "PageUp":
        e.preventDefault();
        goPrev();
        break;
      case "ArrowDown":
      case "PageDown":
      case " ":
        e.preventDefault();
        goNext();
        break;
    }
  }

  // ------------------------------------------------------------ progress

  // Position and progress are two things: the position is the CFI
  // (precise — restore, highlights, kosync), the progress is the
  // percentage interpolated from spine weights ($lib/reading/progress).
  // Every relocation updates both and every save carries both, so a
  // stored record can't hold a CFI that outran its percentage.
  let currentCfi = "";
  let currentIndex = 0;
  let currentSectionPage = 1;
  let sectionPageCounts: number[] = [];
  let currentPage = 0;
  let totalPages = 0;
  let currentPercentage = 0;
  let isAtEnd = false;
  // The restore's own relocation must not be persisted back (a fresh
  // timestamp on an unchanged position would win a later LWW merge).
  let restoringProgress = false;
  // Set on any user move. Decides whether an e-reader position found at
  // open still gets adopted outright or is only offered.
  let userNavigated = false;
  // Peek: a highlight jump is a visit, not a move. Remember where the
  // reader was (the pill offers the way back) and hold saves until they
  // return or start reading here (a page turn).
  let peekReturn: { cfi: string; percentage: number | null } | null = null;
  let peekSaveHold = false;
  // The saved position the book was opened at, until the reader moves on
  // from it. What this screen reports for it is the start of a page, which
  // lies at or before it, and elsewhere on a screen of another size: saved,
  // it would walk the position backwards with every device the book is
  // merely opened on. So nothing is saved while this stands.
  let savedPlace: string | null = null;
  // Position bridged from an e-reader (kosync), newer than the stored CFI.
  let kosyncMarker: {
    percentage: number;
    device: string | null;
    sectionIndex: number | null;
    xpointer: string | null;
  } | null = null;
  let kosyncAutoJump = false;
  // crengine-style xpointer for the current position, computed from the
  // pristine section DOM (the rendered one carries injected overlays that
  // would skew child indices) and shipped with saves so e-readers pulling
  // through kosync land on the paragraph. The cfi tag keeps a stale one
  // from ever being shipped.
  let currentXpointer: string | null = null;
  let currentXpointerCfi = "";
  let saveDebounceTimer: ReturnType<typeof setTimeout> | null = null;
  let progressTimer: ReturnType<typeof setInterval> | null = null;
  const SAVE_DEBOUNCE_MS = 2000;
  // Backup save without activity credit — the debounce covers moves.
  const PROGRESS_SAVE_INTERVAL_MS = 30_000;

  /** Dense weights sized to the spine; uniform fallback when the source
   *  ships none (extraction pending, sideloads, image-only books). */
  function progressWeights(): number[] {
    return usableWeights(sectionWeights, core?.book?.sections.length ?? 0);
  }

  /** A whole number 0..100, whatever comes in: a percentage that is not
   *  a number is shown and saved as none of the book read, never as NaN. */
  function clampPercentage(value: number): number {
    if (!Number.isFinite(value)) return 0;
    return Math.min(100, Math.max(0, Math.round(value)));
  }

  function emitProgress(percentage: number | null = currentPercentage) {
    onprogress?.({ cfi: currentCfi, percentage });
  }

  /** Synthetic whole-book page numbers (the wire's current_page and
   *  total_pages): the sections rendered so far count their pages, the
   *  rest are estimated at their average. */
  function pageNumbers(index: number, page: number) {
    const count = core?.book?.sections.length ?? 1;
    let knownTotal = 0;
    let knownCount = 0;
    for (const n of sectionPageCounts) {
      if (n > 0) {
        knownTotal += n;
        knownCount += 1;
      }
    }
    const estimate =
      knownCount > 0 ? Math.max(1, Math.round(knownTotal / knownCount)) : 1;
    let before = 0;
    let total = 0;
    for (let i = 0; i < count; i++) {
      const n = sectionPageCounts[i] || estimate;
      if (i < index) before += n;
      total += n;
    }
    return { currentPage: before + page, totalPages: total };
  }

  /** The section's parsed, unrendered document — the DOM kosync xpointers
   *  are written against and read from (the core caches it per section). */
  function pristineDoc(index: number): Promise<Document | null> {
    return core?.pristineDocument(index) ?? Promise.resolve(null);
  }

  function rangeIn(doc: Document, cfi: string): Range | null {
    const target = core?.resolve(cfi);
    const anchor =
      target && typeof target.anchor === "function" ? target.anchor(doc) : null;
    return anchor && typeof anchor === "object" && "startContainer" in anchor
      ? (anchor as Range)
      : null;
  }

  async function updateCurrentXpointer(cfi: string, index: number) {
    try {
      const doc = await pristineDoc(index);
      const range = doc ? rangeIn(doc, cfi) : null;
      const xp = range ? xpointerFromRange(range, index) : null;
      // Another relocation may have raced this; only publish for the
      // position we computed for.
      if (cfi === currentCfi) {
        currentXpointer = xp;
        currentXpointerCfi = cfi;
      }
    } catch {
      if (cfi === currentCfi) currentXpointer = null;
    }
  }

  /** Resolve a device xpointer through the section document to a CFI. */
  async function xpointerToCfi(xpointer: string): Promise<string | null> {
    const c = core;
    const parsed = parseKosyncXpointer(xpointer);
    if (!c || !parsed) return null;
    const doc = await pristineDoc(parsed.sectionIndex);
    const range = doc ? resolveXpointerRange(doc, parsed) : null;
    return range ? c.cfiOf(parsed.sectionIndex, range) : null;
  }

  function handleRelocate(r: Relocation) {
    const c = core;
    // (Never a place the reader is: a report without a section.)
    if (!c || !Number.isInteger(r.index) || !c.book?.sections[r.index]) return;
    onrelocate?.(r);
    // Any move but a switch's own landing (and the re-anchoring that
    // follows a layout change) leaves the switch's place behind.
    if (!switchingWritingMode && r.reason !== "anchor")
      writingModeAnchor = null;
    // The paginator reports user moves as page/snap/scroll; navigation,
    // anchor and selection are ours.
    const userMove =
      r.reason === "page" || r.reason === "snap" || r.reason === "scroll";
    // The position is the point where the visible text starts — the same
    // shape the current reader stores, so either reader restores the
    // other's rows.
    currentCfi = r.startCfi;
    currentIndex = r.index;
    // fraction = completed pages over the section's pages, size = one page.
    // A scrolled book has no pages (no size): the counts paged reading
    // left stand as they are, and the page named is the one that share
    // of the section falls on in them.
    const paged = r.size != null;
    const pages = paged
      ? r.size
        ? Math.max(1, Math.round(1 / r.size))
        : 1
      : Math.max(1, sectionPageCounts[r.index] || 1);
    const page = paged
      ? r.size
        ? Math.min(pages, Math.round(r.fraction / r.size) + 1)
        : 1
      : Math.min(pages, Math.floor(r.fraction * pages) + 1);
    currentSectionPage = page;
    if (paged && sectionPageCounts[r.index] !== pages) {
      const next = sectionPageCounts.slice();
      next[r.index] = pages;
      sectionPageCounts = next;
    }
    const numbers = pageNumbers(r.index, page);
    currentPage = numbers.currentPage;
    totalPages = numbers.totalPages;
    void updateCurrentXpointer(r.cfi, r.index);
    trackChapter(r.index, r.range);

    if (userMove) {
      userNavigated = true;
      peekSaveHold = false;
      // Reading on: a chapter that would not load is behind them.
      clearFailure();
    }
    // (A layout change re-anchors the page: no move.)
    if (
      userMove ||
      (!restoringProgress && !peekSaveHold && r.reason !== "anchor")
    )
      savedPlace = null;
    const wasAtEnd = isAtEnd;
    // (Scrolled: the end of the last chapter is on screen — entering
    // that chapter is not the end of the book.)
    isAtEnd = paged
      ? r.index === c.lastLinearIndex() && page >= pages
      : c.atEnd();
    currentPercentage = isAtEnd
      ? 100
      : clampPercentage(
          percentFromPosition(progressWeights(), r.index, r.fraction),
        );
    emitProgress();
    if (isAtEnd && !wasAtEnd) onatend?.();

    if (restoringProgress || peekSaveHold || savedPlace) return;
    debouncedSave();
    if (userMove) onactivity?.();
    rememberProgress(bookId, currentCfi, currentPercentage, {
      currentPage,
      totalPages,
      sectionIndex: currentIndex,
      sectionPage: currentSectionPage,
      sectionPageCounts: densePageCounts(sectionPageCounts),
      fontSize,
    });
  }

  function debouncedSave() {
    if (saveDebounceTimer) clearTimeout(saveDebounceTimer);
    saveDebounceTimer = setTimeout(() => void saveProgress(), SAVE_DEBOUNCE_MS);
  }

  /** One builder for the normal save and the unload beacon so the two
   *  payloads can't drift. Units: reader percentage 0..100, locator
   *  totalProgression 0..1. */
  function buildProgressSave(trackActivity: boolean): ProgressSave {
    return {
      locator: locatorFromCfi(savedPlace ?? currentCfi, {
        totalProgression: currentPercentage / 100,
        position: currentPage,
      }),
      fontSize,
      sectionIndex: currentIndex,
      sectionPage: currentSectionPage,
      // Dense: a jump leaves holes for the sections it skipped, which
      // map() would keep and JSON turn into nulls the server refuses.
      sectionPageCounts: densePageCounts(sectionPageCounts),
      totalPages,
      // Only the xpointer computed for exactly this CFI; absent → the
      // server degrades to chapter-start synthesis.
      xpointer: currentXpointerCfi === currentCfi ? currentXpointer : null,
      trackActivity,
    };
  }

  function canSave() {
    return !!currentCfi && !peekSaveHold && !savedPlace;
  }

  async function saveProgress(trackActivity = true) {
    if (canSave()) await sendProgress(trackActivity);
  }

  async function sendProgress(trackActivity: boolean) {
    try {
      await sync.saveProgress(bookId, buildProgressSave(trackActivity));
    } catch {
      // the next move or the interval retries
    }
  }

  /** Parent-triggered save (manual sync buttons): cancel the debounce and
   *  persist the current position right now, moved or not — it is what the
   *  push that follows has to send. */
  export async function flushProgress(): Promise<void> {
    if (saveDebounceTimer) clearTimeout(saveDebounceTimer);
    if (currentCfi && !peekSaveHold) await sendProgress(false);
  }

  function handleBeforeUnload() {
    if (!canSave()) return;
    sync.saveProgressBeacon(bookId, buildProgressSave(false));
  }

  interface SavedProgress {
    cfi: string | null;
    percentage: number | null;
    sectionPageCounts: number[];
    devicePosition: ProgressState["devicePosition"];
    /** Only the copy kept here: whether it was ever saved is not known. */
    unconfirmed?: boolean;
  }

  async function loadSavedProgress(): Promise<SavedProgress | null> {
    try {
      const state = await sync.getProgress(bookId);
      if (!state) return null;
      const total = state.locator?.locations.totalProgression;
      return {
        cfi: state.locator ? cfiOfLocator(state.locator) : null,
        percentage: total == null ? null : total * 100,
        sectionPageCounts: state.sectionPageCounts ?? [],
        devicePosition: state.devicePosition,
      };
    } catch {
      // API unreachable (an iOS PWA resumed offline): the copy kept here.
      const kept = recallProgress(bookId);
      return (
        kept && {
          cfi: kept.cfi,
          percentage: kept.percentage,
          sectionPageCounts: densePageCounts(
            kept.extra.sectionPageCounts as Parameters<
              typeof densePageCounts
            >[0],
          ),
          devicePosition: null,
          unconfirmed: true,
        }
      );
    }
  }

  // ------------------------------------------- waiting for a chapter

  // A destination in a chapter that still has to be fetched is waited
  // for (the core keeps the reader on the page they came from meanwhile)
  // and a wait that gets long says so: a small spinner, only once it has
  // lasted this long.
  const SPINNER_DELAY_MS = 400;
  let showSpinner = $state(false);
  let spinnerTimer: ReturnType<typeof setTimeout> | null = null;

  function handlePending(waiting: boolean) {
    if (spinnerTimer) clearTimeout(spinnerTimer);
    spinnerTimer = null;
    if (!waiting) {
      showSpinner = false;
      return;
    }
    spinnerTimer = setTimeout(() => {
      spinnerTimer = null;
      showSpinner = true;
    }, SPINNER_DELAY_MS);
  }

  // Whether the book comes over the network section by section (a copy
  // on the device never waits and never fails this way).
  let streamed = false;
  // The destination that could not be loaded, as a way to ask again.
  let failure: { retry: () => unknown } | null = null;
  // The page's "try again", while it is in flight.
  let retrying: Promise<boolean> | null = null;

  function setFailure(retry: () => unknown) {
    failure = { retry };
    onloadfailure?.(true);
  }

  function clearFailure() {
    if (!failure) return;
    failure = null;
    onloadfailure?.(false);
  }

  /**
   * The page says so (a toast); this is its "try again". Resolves to
   * whether that is answered: the chapter is on screen (or the reader
   * has moved on). The failure stands while the attempt is in flight,
   * and still stands if it fails — said again (`onloadfailure(true)`).
   *
   * (Offline too the chapter is asked for, as for any jump — see
   * reach().)
   */
  export function retryLoad(): Promise<boolean> {
    if (retrying) return retrying;
    const f = failure;
    if (!f) return Promise.resolve(true);
    retrying = (async () => {
      try {
        await f.retry();
      } catch (e) {
        console.warn(e);
      }
      retrying = null;
      return failure === null;
    })();
    return retrying;
  }

  export function dismissLoadFailure() {
    clearFailure();
  }

  type Outcome = "reached" | "unresolved" | "failed";

  /**
   * Go to `target`. "unresolved": it names nothing in this book (or no
   * place in its section) — the caller may know a coarser one. "failed":
   * its chapter could not be loaded, or the reader went elsewhere first;
   * they are where they were, nothing about their place has changed, and
   * (for a failed load) the page offers `again`.
   *
   * Offline, a chapter that is not in memory is asked for all the same,
   * once: the browser's HTTP cache may hold it, the connection may be
   * back before the app has heard, and a request that cannot go out
   * fails at once. Nothing here asks twice.
   */
  async function reach(
    target: NavInput,
    again: () => unknown,
  ): Promise<Outcome> {
    const c = core;
    if (!c) return "failed";
    try {
      if ((await c.goTo(target)) == null) return "unresolved";
      clearFailure();
      return "reached";
    } catch (e) {
      if (!isSectionLoadError(e)) return "unresolved";
      // (The core has reported the failure; asking again goes the way
      // the reader came.)
      if (!e.abandoned && failure) failure.retry = again;
      return "failed";
    }
  }

  /** A turn's chapter could not be loaded (a jump's failure passes
   *  through reach(), which then puts its own way back in). */
  function handleLoadFail() {
    // (Nothing in a successful retry says the failure is over the way
    // reach() does for a jump: said here.)
    setFailure(() =>
      core?.retry().then(clearFailure, (e: unknown) => {
        if (!isSectionLoadError(e)) console.warn(e);
      }),
    );
  }

  /** Programmatic navigation that must not count as reading. Resolves to
   *  whether the target was reached; rejects when its chapter could not
   *  be loaded (the book cannot be opened there). */
  async function navigateQuietly(target: NavInput): Promise<boolean> {
    const c = core;
    if (!c) return false;
    restoringProgress = true;
    try {
      return (await c.goTo(target)) != null;
    } catch (e) {
      if (isSectionLoadError(e)) throw e;
      return false;
    } finally {
      restoringProgress = false;
    }
  }

  /** Open at the saved position: the explicit target as a visit, else the
   *  saved CFI, else (the file was rewritten since it was recorded) the
   *  stored percentage, else the first section. A chapter that does not
   *  load ends the attempt — opening somewhere else instead would put the
   *  reader, and soon their saved place, where they never were. */
  async function restorePosition(c: ReaderCore, saved: SavedProgress | null) {
    sectionPageCounts = densePageCounts(saved?.sectionPageCounts);
    if (saved?.percentage != null) {
      currentPercentage = clampPercentage(saved.percentage);
    }
    emitProgress();
    const place = saved?.unconfirmed ? null : (saved?.cfi ?? null);
    if (initialCfi) {
      savedPlace = place;
      startPeek(saved?.cfi ?? null, saved?.percentage ?? null);
      if (await navigateQuietly(initialCfi)) return;
      // A dead jump target gets no percentage fallback: progress isn't
      // where they asked to go.
      await navigateQuietly(c.firstLinearIndex());
      return;
    }
    if (saved?.cfi) {
      if (await navigateQuietly(saved.cfi)) {
        savedPlace = place;
        return;
      }
      const landing =
        saved.percentage != null ? percentTarget(saved.percentage) : null;
      if (saved.percentage != null && landing) {
        dismissMenu();
        if (await navigateQuietly(landing)) {
          onrestorefallback?.(saved.percentage);
          return;
        }
      }
    }
    await navigateQuietly(c.firstLinearIndex());
  }

  /** Where a percentage lands on the weight scale: the section, and the
   *  fraction of it. */
  function percentTarget(pct: number): NavInput | null {
    if (!core?.book) return null;
    const weights = progressWeights();
    if (!weights.length) return null;
    const { sectionIndex, fraction } = positionFromPercent(weights, pct);
    return { index: sectionIndex, fraction };
  }

  async function reachPercentage(
    pct: number,
    again: () => unknown,
  ): Promise<Outcome> {
    const target = percentTarget(pct);
    if (!target) return "unresolved";
    dismissMenu();
    return reach(target, again);
  }

  /** Seek to a percentage on the weight scale: the section it lands in,
   *  then the page at that fraction of it. */
  export async function displayPercentage(pct: number): Promise<boolean> {
    const outcome = await reachPercentage(pct, () => displayPercentage(pct));
    return outcome === "reached";
  }

  /** A move the reader makes themselves ends a peek and counts as
   *  reading from the moment it is asked for — unless it never happens
   *  (its chapter does not load): then nothing has changed. */
  async function asReader(move: () => Promise<Outcome>): Promise<boolean> {
    const before = { userNavigated, peekSaveHold };
    userNavigated = true;
    peekSaveHold = false;
    const outcome = await move();
    if (outcome === "failed") ({ userNavigated, peekSaveHold } = before);
    return outcome === "reached";
  }

  /** The scrubber: a seek is the reader choosing to read elsewhere. */
  export function seekPercentage(pct: number): Promise<boolean> {
    return asReader(() => reachPercentage(pct, () => seekPercentage(pct)));
  }

  /** Navigate as the reader (TOC, search): ends a peek, counts as a move. */
  export function displayCfi(
    target: NavInput,
    again: () => unknown = () => displayCfi(target),
  ): Promise<boolean> {
    dismissMenu();
    return asReader(() => reach(target, again));
  }

  export function getCurrentCfi(): string {
    return currentCfi;
  }

  function startPeek(cfi: string | null, percentage: number | null) {
    if (!cfi) return; // nothing to lose — the book has no position yet
    peekReturn = { cfi, percentage };
    peekSaveHold = true;
    onpeekchange?.({ percentage });
  }

  export async function returnFromPeek() {
    const c = core;
    const peek = peekReturn;
    if (!peek || !c) return;
    const { cfi, percentage } = peek;
    peekReturn = null;
    peekSaveHold = false;
    onpeekchange?.(null);
    dismissMenu();
    const again = () => returnFromPeek();
    // Back to the saved position: as at opening, no move.
    if (savedPlace) restoringProgress = true;
    let outcome = await reach(cfi, again);
    restoringProgress = false;
    if (outcome === "unresolved") {
      savedPlace = null;
      if (percentage != null)
        outcome = await reachPercentage(percentage, again);
    }
    // The way back did not load: still visiting, the way back still
    // offered.
    if (outcome === "failed" && !peekReturn) {
      peekReturn = peek;
      peekSaveHold = true;
      onpeekchange?.({ percentage });
    }
  }

  /**
   * Act on an e-reader position bridged from kosync. Never read here →
   * adopt the device position outright; otherwise (positions meaningfully
   * apart) let the page offer the jump — the local CFI stays authoritative
   * until the user accepts.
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
    // currentPercentage is CFI-derived by now (the restore's relocation
    // recomputed it), not the bridge-written stored value.
    if (Math.abs(marker.percentage - currentPercentage) > 1) {
      onkosyncposition?.({
        ...marker,
        autoJumped: false,
        localPercentage: currentPercentage,
      });
    }
  }

  /**
   * Jump to an e-reader position, best anchor first: the device xpointer
   * walked through the section DOM (paragraph-level), the percentage when
   * it lands in the hinted chapter, that chapter's start, the raw
   * percentage.
   */
  export async function displayKosyncPosition(
    pct: number,
    sectionIndex: number | null,
    xpointer: string | null = null,
  ): Promise<boolean> {
    const c = core;
    if (!c) return false;
    if (xpointer) {
      try {
        const cfi = await xpointerToCfi(xpointer);
        if (cfi && (await c.goTo(cfi))) return true;
      } catch {
        // best-effort — fall through to the coarser anchors
      }
    }
    if (sectionIndex != null) {
      const landing = positionFromPercent(progressWeights(), pct);
      if (landing.sectionIndex === sectionIndex) return displayPercentage(pct);
      try {
        if (await c.goTo(sectionIndex)) return true;
      } catch {
        // fall through
      }
    }
    return displayPercentage(pct);
  }

  // ------------------------------------------------------- table of contents

  // TOC entries resolved to spine indices once per book; the active entry
  // is re-derived on every relocation from the visible range.
  let tocEntries: TocEntry[] = [];
  let activeTocHref: string | null = null;

  // Which entries lead to a chapter that cannot be shown right now: the
  // connection is gone and the chapter's document is not in memory.
  // Re-derived when the connection changes and whenever one more
  // section's document arrives — never by asking the network.
  let tocVersion = $state(0);
  let availability = $state(0);
  let unavailableKey = "";
  $effect(() => {
    void tocVersion;
    void availability;
    const c = core;
    const hrefs =
      c && offline && untrack(() => streamed)
        ? tocEntries
            .filter((entry) => !c.sectionAvailable(entry.index))
            .map((entry) => entry.href)
        : [];
    const key = hrefs.join("\n");
    if (key === unavailableKey) return;
    unavailableKey = key;
    onunavailable?.(hrefs);
  });

  function trackChapter(index: number, range: Range | null) {
    const entry = activeTocEntry(tocEntries, index, range);
    const href = entry?.href ?? null;
    if (href === activeTocHref) return;
    activeTocHref = href;
    onchapter?.({ href, label: entry?.label ?? null });
  }

  /** TOC navigation: a TOC href, or a spine index (the recap's sections). */
  export function displayChapter(target: NavInput) {
    return displayCfi(target);
  }

  /** TOC label of the chapter a seek to `pct` would land in — the
   *  scrubber's drag bubble. Section-level: the seek target has no
   *  rendered page to refine fragment entries against. */
  export function chapterAtPercentage(pct: number): string | null {
    const weights = progressWeights();
    if (!weights.length) return null;
    return tocLabelForSection(
      tocEntries,
      positionFromPercent(weights, pct).sectionIndex,
    );
  }

  // --------------------------------------------------------------- search

  const SEARCH_FLASH_KEY = "__search-flash";
  let flashTimer: ReturnType<typeof setTimeout> | null = null;

  /** Search the book, reporting the results found so far after every
   *  section with hits (the sidebar's progressive list). */
  export async function searchBook(
    query: string,
    onResults: (results: SearchResult[]) => void,
    signal?: AbortSignal,
  ): Promise<void> {
    const c = core;
    if (!c?.book) return;
    const all: SearchResult[] = [];
    for await (const { index, hits } of c.search(query, signal)) {
      if (signal?.aborted) return;
      if (!hits.length) continue;
      const sectionLabel =
        tocLabelForSection(tocEntries, index) ?? `Section ${index + 1}`;
      for (const hit of hits) {
        all.push({
          cfi: hit.cfi,
          excerpt: hit.excerpt,
          sectionLabel,
          sectionIndex: index,
        });
      }
      onResults([...all]);
    }
    if (!signal?.aborted) onResults([...all]);
  }

  /** Jump to a hit and flash the matched text so the eye finds it. The
   *  flash is a transient mark on the highlight layer — it reflows with
   *  the page like any highlight and never touches the section DOM. */
  export async function displaySearchResult(cfi: string) {
    clearSearchFlash();
    const reached = await displayCfi(cfi, () => displaySearchResult(cfi));
    if (destroyed || !reached) return;
    layer?.set({
      key: SEARCH_FLASH_KEY,
      cfi,
      style: { kind: "highlight", color: HIGHLIGHT_COLORS.orange },
    });
    flashTimer = setTimeout(clearSearchFlash, 3000);
  }

  function clearSearchFlash() {
    if (flashTimer) clearTimeout(flashTimer);
    flashTimer = null;
    layer?.delete(SEARCH_FLASH_KEY);
  }

  // ------------------------------------------------------------ footnotes

  let showFootnote = $state(false);
  let footnoteContent = $state("");
  // The section the note came from: links inside the popup resolve
  // against it.
  let footnoteSourcePath = $state("");

  const EPUB_NS = "http://www.idpf.org/2007/ops";
  const NOTE_REF_TYPES = ["noteref", "biblioref", "glossref"];
  const NOTE_REF_ROLES = ["doc-noteref", "doc-biblioref", "doc-glossref"];

  /** What the link declares itself to be (EPUB structural semantics /
   *  DPUB-ARIA); both the namespaced and the HTML-parsed attribute forms. */
  function linkKinds(a: HTMLAnchorElement) {
    const typeAttr =
      a.getAttributeNS(EPUB_NS, "type") ?? a.getAttribute("epub:type") ?? "";
    const types = new Set(typeAttr.split(/\s+/));
    const roles = new Set((a.getAttribute("role") ?? "").split(/\s+/));
    return {
      noteref:
        NOTE_REF_TYPES.some((t) => types.has(t)) ||
        NOTE_REF_ROLES.some((r) => roles.has(r)),
      backlink: types.has("backlink") || roles.has("doc-backlink"),
    };
  }

  /**
   * An internal link in a section. A fragment link within the same
   * section, or one declared as a note reference (endnotes usually live
   * in their own file), shows its target in a popup — unless the target
   * is a bare marker (a number, a return arrow), which is a jump. Whole-
   * file links, other cross-section links and declared backlinks navigate.
   */
  function handleLink(detail: {
    href: string;
    index: number;
    anchor: HTMLAnchorElement;
  }): boolean {
    const c = core;
    if (!c || !detail.href.includes("#")) return false;
    const kinds = linkKinds(detail.anchor);
    if (kinds.backlink) return false;
    const target = c.resolve(detail.href);
    if (!target || typeof target.anchor !== "function") return false;
    if (target.index !== detail.index && !kinds.noteref) return false;
    void openFootnote(detail.href, target);
    return true;
  }

  async function openFootnote(href: string, target: NavTarget) {
    const c = core;
    const doc = c ? await c.pristineDocument(target.index) : null;
    const anchor = typeof target.anchor === "function" ? target.anchor : null;
    const el = doc && anchor ? anchor(doc) : null;
    const element =
      el && typeof el === "object" && "innerHTML" in el
        ? (el as Element)
        : null;
    if (!element || (element.textContent ?? "").trim().length < 2) {
      void displayCfi(href);
      return;
    }
    footnoteSourcePath = c?.book?.sections[target.index]?.id ?? "";
    footnoteContent = element.innerHTML;
    dismissMenu();
    showFootnote = true;
  }

  // Weights can arrive after the first render (the page fetches them
  // alongside the book): re-measure the current position on the new ruler.
  $effect(() => {
    const weights = sectionWeights;
    const c = core;
    const loc = c?.lastLocation;
    if (!c || !loc) return;
    const ruler = usableWeights(weights, c.book?.sections.length ?? 0);
    if (!isAtEnd) {
      currentPercentage = clampPercentage(
        percentFromPosition(ruler, loc.index, loc.fraction),
      );
      emitProgress();
    }
    onticks?.(sectionTickPercents(ruler));
  });

  // ---------------------------------------------------------- highlights

  let highlights: HighlightOut[] = $state([]);
  // Anchors that neither resolve nor heal — a jump goes to the section.
  let brokenHighlightIds = new Set<string>();
  let noteEditorHighlight: HighlightOut | null = $state(null);
  let layer: AnnotationLayer | null = null;
  let healAbort: AbortController | null = null;

  // Last-used color+style (raw encoded, e.g. "blue:underline") — the plain
  // highlighter button repeats it, the picker row overrides it. Same key
  // as the current reader: one preference for both.
  const HIGHLIGHT_STYLE_KEY = "reader-highlight-style";
  let lastHighlightRaw = $state("yellow");

  function rememberHighlightRaw(raw: string) {
    lastHighlightRaw = raw;
    try {
      localStorage.setItem(HIGHLIGHT_STYLE_KEY, raw);
    } catch {
      // private mode etc. — losing the preference is fine
    }
  }

  // The stored color string may carry a style suffix ("yellow:underline",
  // see highlight-style.ts); resolve it to what the overlayer paints.
  function annotationOf(h: HighlightOut): Annotation {
    const { color, style } = parseHighlightColor(h.color);
    const palette =
      style === "highlight" ? HIGHLIGHT_COLORS : HIGHLIGHT_LINE_COLORS;
    return {
      key: h.id,
      cfi: h.cfi_range,
      style: { kind: style, color: palette[color] ?? palette.yellow },
    };
  }

  function sectionIndexOf(
    h: Pick<HighlightOut, "cfi_range" | "section_index">,
  ) {
    return h.section_index ?? sectionIndexFromCfi(h.cfi_range);
  }

  function applyHighlights(list: HighlightOut[]) {
    highlights = list;
    layer?.replaceAll(list.map(annotationOf));
    onhighlightschange?.(list);
  }

  /**
   * Verify every highlight's anchor against the book and heal the ones the
   * file rewrite moved: redraw, persist the new anchor, and report the
   * rest as broken so the list can say so.
   */
  async function healHighlights() {
    const c = core;
    const book = c?.book;
    if (!c || !book || highlights.length === 0) return;
    healAbort?.abort();
    const controller = new AbortController();
    healAbort = controller;
    const liveDocs = new Map<number, Document>();
    for (const { index, doc } of c.getContents()) liveDocs.set(index, doc);
    try {
      const report = await verifyAnchors(
        book,
        highlights.map((h) => ({
          id: h.id,
          cfi: h.cfi_range,
          text: h.text,
          prefix: h.prefix,
          suffix: h.suffix,
          sectionIndex: h.section_index,
        })),
        { liveDocs, signal: controller.signal },
      );
      if (controller.signal.aborted || destroyed) return;
      for (const heal of report.healed) {
        const h = highlights.find((x) => x.id === heal.id);
        if (!h) continue;
        h.cfi_range = heal.cfi;
        h.section_index = heal.sectionIndex;
        layer?.set(annotationOf(h));
        // Silent by design: the writeback can 404 when the highlight was
        // deleted elsewhere meanwhile; the healed anchor still draws.
        sync
          .updateHighlight(bookId, heal.id, {
            cfi_range: heal.cfi,
            section_index: heal.sectionIndex,
          })
          .catch(() => {});
      }
      if (report.healed.length) {
        highlights = [...highlights];
        onhighlightschange?.(highlights);
      }
      brokenHighlightIds = new Set(report.broken);
      if (report.broken.length) onbrokenhighlights?.(report.broken);
    } catch (e) {
      console.error(e);
    }
  }

  const QUOTE_CONTEXT = 48;

  /** W3C TextQuoteSelector-style context around a selection, taken from
   *  the boundary text nodes — what re-anchors a highlight whose CFI
   *  stops resolving after the book file is rewritten. The text nodes are
   *  read as the book wrote them: one that a forced vertical layout split
   *  around an upright number gives the context its unsplit self would. */
  function quoteContext(range: Range): { prefix: string; suffix: string } {
    let prefix = "";
    let suffix = "";
    const r = unwrapBoundaries(range);
    const sc = r.startContainer;
    if (sc.nodeType === Node.TEXT_NODE) {
      const { text, offset } = wholeText(sc, r.startOffset);
      prefix = text.slice(Math.max(0, offset - QUOTE_CONTEXT), offset);
    }
    const ec = r.endContainer;
    if (ec.nodeType === Node.TEXT_NODE) {
      const { text, offset } = wholeText(ec, r.endOffset);
      suffix = text.slice(offset, offset + QUOTE_CONTEXT);
    }
    return { prefix, suffix };
  }

  async function handleHighlight(raw?: string): Promise<HighlightOut | null> {
    const cfi = selectedCfi;
    const text = selectedText;
    const prefix = selectedPrefix;
    const suffix = selectedSuffix;
    const index = selectedIndex ?? core?.currentIndex() ?? null;
    dismissMenu();
    if (!cfi || !text) return null;
    const colorRaw = raw ?? lastHighlightRaw;
    rememberHighlightRaw(colorRaw);
    try {
      const created = await sync.createHighlight(bookId, {
        cfi_range: cfi,
        text,
        color: colorRaw,
        prefix: prefix || null,
        suffix: suffix || null,
        section_index: index ?? sectionIndexFromCfi(cfi),
      });
      highlights = [...highlights, created];
      layer?.set(annotationOf(created));
      onhighlightschange?.(highlights);
      toastStore.success(m.highlight_saved());
      return created;
    } catch (e) {
      toastStore.error((e as Error).message);
      return null;
    }
  }

  /** Change color/style of the existing highlight under the menu. */
  async function handleRestyle(raw: string) {
    const target = existingHighlight;
    dismissMenu();
    if (!target || target.color === raw) return;
    rememberHighlightRaw(raw);
    try {
      const updated = await sync.updateHighlight(bookId, target.id, {
        color: raw,
      });
      highlights = highlights.map((h) => (h.id === updated.id ? updated : h));
      layer?.set(annotationOf(updated));
      onhighlightschange?.(highlights);
    } catch (e) {
      toastStore.error((e as Error).message);
    }
  }

  async function handleNote() {
    if (existingHighlight) {
      const target = existingHighlight;
      dismissMenu();
      noteEditorHighlight = target;
      return;
    }
    // New selection: create the highlight first, then attach the note.
    const created = await handleHighlight();
    if (created) noteEditorHighlight = created;
  }

  async function handleNoteSave(note: string) {
    const target = noteEditorHighlight;
    if (!target) return;
    try {
      // Empty string clears the note (backend excludes only None).
      const updated = await sync.updateHighlight(bookId, target.id, { note });
      highlights = highlights.map((h) => (h.id === updated.id ? updated : h));
      onhighlightschange?.(highlights);
      toastStore.success(m.highlight_note_saved());
      noteEditorHighlight = null;
    } catch (e) {
      toastStore.error((e as Error).message);
    }
  }

  function handleShare() {
    const target = existingHighlight;
    dismissMenu();
    if (target) onshare?.(target);
  }

  function handleCompanion() {
    const cfiRange = selectedCfi;
    const text = selectedText;
    dismissMenu();
    if (cfiRange && text) oncompanion?.({ cfiRange, text });
  }

  function handleIllustrate() {
    const cfiRange = selectedCfi;
    const text = selectedText;
    dismissMenu();
    if (cfiRange && text) onillustrate?.({ cfiRange, text });
  }

  async function handleRemoveHighlight() {
    const target = existingHighlight;
    dismissMenu();
    if (!target) return;
    try {
      await removeHighlight(target);
      toastStore.success(m.book_highlight_removed());
    } catch (e) {
      toastStore.error((e as Error).message);
    }
  }

  /** Delete a highlight: the mark and the list entry go first and come
   *  back if the delete fails (the error is rethrown for the caller). */
  export async function removeHighlight(hl: HighlightOut) {
    const prev = highlights;
    highlights = highlights.filter((h) => h.id !== hl.id);
    layer?.delete(hl.id);
    onhighlightschange?.(highlights);
    try {
      await sync.deleteHighlight(bookId, hl.id);
    } catch (e) {
      highlights = prev;
      layer?.set(annotationOf(hl));
      onhighlightschange?.(highlights);
      throw e;
    }
  }

  /** Jump to a highlight as a visit: the pre-jump position stays the
   *  saved progress (and the pill's return target) until the reader turns
   *  a page. One known to be un-anchorable jumps to its section instead. */
  export async function displayHighlight(hl: HighlightOut) {
    dismissMenu();
    const before = { userNavigated, peek: peekReturn };
    const visiting = peekSaveHold;
    if (!visiting)
      startPeek(savedPlace ?? (currentCfi || null), currentPercentage);
    userNavigated = true;
    const index = brokenHighlightIds.has(hl.id) ? sectionIndexOf(hl) : null;
    const outcome = await reach(index ?? hl.cfi_range, () =>
      displayHighlight(hl),
    );
    // Its chapter did not load: no visit began.
    if (outcome === "failed") {
      userNavigated = before.userNavigated;
      if (!visiting && peekReturn && peekReturn !== before.peek) {
        peekReturn = before.peek;
        peekSaveHold = false;
        onpeekchange?.(null);
      }
    }
  }

  // --------------------------------------------------- selection + menu

  let showMenu = $state(false);
  let menuX = $state(0);
  let menuY = $state(0);
  let menuEl: HTMLDivElement | undefined = $state();
  let menuShownAt = 0;
  // A tap that dismissed the menu (touchend) is followed by the browser's
  // synthesized click: that click must not read as a chrome toggle.
  let menuDismissedAt = 0;
  let selectedText = $state("");
  let selectedRange: Range | null = null;
  let selectedCfi = "";
  /** The section the selection is in, and its document: on the scroll
   *  strip that is the chapter touched, not always the one being read. */
  let selectedIndex: number | null = null;
  let selectedDoc: Document | null = null;
  let selectedPrefix = "";
  let selectedSuffix = "";
  /** The saved highlight the menu is on (restyle/remove), or null for a
   *  fresh selection. */
  let existingHighlight: HighlightOut | null = $state(null);
  // Height fallbacks before the first render: the single action bar, or
  // the two-pill stack (picker + actions) shown on an existing highlight.
  const MENU_H = 44;
  const MENU_H_STACKED = 96;

  function setClampedMenuPosition(x: number, y: number) {
    const cw = wrapper?.clientWidth ?? window.innerWidth;
    const menuW = menuEl?.offsetWidth ?? 0;
    // Centered via -translate-x-1/2; clamp once the width is measurable.
    menuX =
      menuW > 0 ? Math.max(menuW / 2 + 8, Math.min(cw - menuW / 2 - 8, x)) : x;
    // Above the viewport → show below the selection instead.
    const fallbackH = existingHighlight ? MENU_H_STACKED : MENU_H;
    const menuH = menuEl?.offsetHeight || fallbackH;
    menuY = y < menuH + 8 ? y + menuH + 16 : y;
  }

  /** Show the menu above a range in a section document. Range rects are in
   *  iframe coordinates; the iframe element's rect (which already reflects
   *  the container's scroll) maps them into the wrapper. `existing` is the
   *  saved highlight the range belongs to; a fresh selection that exactly
   *  matches a saved one counts as that one. */
  function showMenuFor(
    doc: Document,
    range: Range,
    text: string,
    existing: HighlightOut | null = null,
  ) {
    const { x, y } = menuPoint(doc, range);
    const c = core;
    const index = sectionOf(doc);
    // One selection at a time: each chapter of the strip has its own.
    if (c?.scrolled)
      for (const other of c.getContents())
        if (other.doc !== doc) clearSelectionIn(other.doc);
    let cfi = "";
    try {
      cfi = c && index != null ? c.cfiOf(index, range) : "";
    } catch {
      cfi = "";
    }
    selectedRange = range;
    selectedText = text;
    selectedCfi = cfi;
    selectedIndex = index;
    selectedDoc = doc;
    const ctx = quoteContext(range);
    selectedPrefix = ctx.prefix;
    selectedSuffix = ctx.suffix;
    existingHighlight =
      existing ?? highlights.find((h) => h.cfi_range === cfi) ?? null;
    setClampedMenuPosition(x, y);
    showMenu = true;
    menuShownAt = Date.now();
    // The clamp needs the menu's measured size and the menu remounts on
    // every open: tick() resolves after the mount but before paint, so the
    // first frame drawn is already clamped.
    void tick().then(() => {
      if (showMenu) setClampedMenuPosition(x, y);
    });
  }

  /** Where the menu stands for a range of a section document, in the
   *  wrapper's coordinates. The frame's rect already has the paginator's
   *  scroll — and the scroll strip's, down or leftward — in it. */
  function menuPoint(doc: Document, range: Range) {
    const fr = doc.defaultView?.frameElement?.getBoundingClientRect();
    const wr = wrapper.getBoundingClientRect();
    const rect = range.getBoundingClientRect();
    return {
      x: rect.left + rect.width / 2 + (fr?.left ?? 0) - wr.left,
      y: rect.top - 8 + (fr?.top ?? 0) - wr.top,
      // Whether any of the range is on screen.
      visible:
        rect.bottom + (fr?.top ?? 0) > wr.top &&
        rect.top + (fr?.top ?? 0) < wr.bottom &&
        rect.right + (fr?.left ?? 0) > wr.left &&
        rect.left + (fr?.left ?? 0) < wr.right,
    };
  }

  /** The strip scrolled under an open menu: it goes with its text, and
   *  away with it when that has left the screen. */
  let menuFollowAsked = false;
  function followMenu() {
    if (!showMenu || menuFollowAsked) return;
    menuFollowAsked = true;
    requestAnimationFrame(() => {
      menuFollowAsked = false;
      const range = selectedRange;
      const doc = selectedDoc;
      if (!showMenu || !range || !doc) return;
      const { x, y, visible } = menuPoint(doc, range);
      if (visible) setClampedMenuPosition(x, y);
      else dismissMenu();
    });
  }

  /** The section a rendered document is: the one on screen in the paged
   *  modes, any chapter mounted on the scroll strip. */
  function sectionOf(doc: Document): number | null {
    const c = core;
    if (!c) return null;
    return (
      c.getContents().find((content) => content.doc === doc)?.index ??
      c.currentIndex()
    );
  }

  /** How the highlight layer is asked about a document: by the document
   *  on the scroll strip, where every chapter has its own surface. */
  function surfaceOf(doc: Document): Document | undefined {
    return core?.scrolled ? doc : undefined;
  }

  function hasLiveSelection(win: Window) {
    const sel = win.getSelection();
    return !!sel && !sel.isCollapsed && sel.toString().trim() !== "";
  }

  /** Non-iOS: the native selection is the source of truth. */
  function tryShowMenuFromSelection(doc: Document, win: Window) {
    if (!hasLiveSelection(win)) {
      // On the strip a drag can end over another chapter than the one it
      // selected in: the selection is where it began.
      const c = core;
      if (!c?.scrolled) return;
      const other = c
        .getContents()
        .find((x) => x.doc.defaultView && hasLiveSelection(x.doc.defaultView));
      if (other && other.doc !== doc)
        tryShowMenuFromSelection(other.doc, other.doc.defaultView!);
      return;
    }
    const sel = win.getSelection()!;
    const snapped = snapRangeToWordBounds(sel.getRangeAt(0));
    const text = snapped.toString().trim();
    if (!text) return;
    showMenuFor(doc, snapped, text);
  }

  function clearSelectionIn(doc: Document | undefined) {
    if (!doc) return;
    doc.body?.classList.remove("beepub-selecting");
    doc.defaultView?.getSelection()?.removeAllRanges();
    const overlay = doc.getElementById("beepub-sel-overlay");
    if (overlay) overlay.innerHTML = "";
  }

  function dismissMenu() {
    if (!showMenu && !selectedRange) return;
    menuDismissedAt = Date.now();
    showMenu = false;
    selectedRange = null;
    existingHighlight = null;
    clearSelectionIn(selectedDoc ?? core?.getContents()[0]?.doc);
    selectedDoc = null;
  }

  async function handleCopy() {
    const text = selectedText;
    dismissMenu();
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      toastStore.success(m.highlight_copied());
    } catch {
      toastStore.error(m.highlight_copy_failed());
    }
  }

  // ------------------------------------------------------- illustrations

  // AI illustrations attached to passages — a BeePub-server feature (not
  // part of SyncBackend), addressed by aiBookId. Drawn as markers on the
  // same layer as the highlights; the page owns the viewer and the
  // generation flow, this component owns the marks and the taps.
  let illustrations: IllustrationOut[] = $state([]);
  const ILLUSTRATION_KEY = "ill:";

  function illustrationAnnotation(ill: IllustrationOut): Annotation {
    return {
      key: ILLUSTRATION_KEY + ill.id,
      cfi: ill.cfi_range,
      style: {
        kind: "illustration",
        color: "",
        pulse: ill.status === "generating",
      },
    };
  }

  /** Markers for the completed and the generating ones; failed and
   *  pending rows stay in the list (the sidebar shows them) unmarked. */
  function markable(ill: IllustrationOut) {
    return ill.status === "completed" || ill.status === "generating";
  }

  function applyIllustrations(list: IllustrationOut[]) {
    const l = layer;
    if (l) {
      for (const ill of illustrations)
        if (!list.some((x) => x.id === ill.id))
          l.delete(ILLUSTRATION_KEY + ill.id);
      for (const ill of list) {
        if (markable(ill)) l.set(illustrationAnnotation(ill));
        else l.delete(ILLUSTRATION_KEY + ill.id);
      }
    }
    illustrations = list;
    onillustrationschange?.(list);
  }

  /** Add or update one (a new generation, a poll result). */
  export function addIllustrationAnnotation(ill: IllustrationOut) {
    const exists = illustrations.some((x) => x.id === ill.id);
    applyIllustrations(
      exists
        ? illustrations.map((x) => (x.id === ill.id ? ill : x))
        : [...illustrations, ill],
    );
  }

  export function removeIllustrationAnnotation(cfiRange: string) {
    applyIllustrations(illustrations.filter((x) => x.cfi_range !== cfiRange));
  }

  export function updateIllustrations(list: IllustrationOut[]) {
    applyIllustrations(list);
  }

  // ------------------------------------------------------------ gestures

  /** The saved highlight under a point of the section document, if any. */
  function highlightAt(x: number, y: number, doc: Document) {
    const key = layer?.hitTest(x, y, surfaceOf(doc));
    if (!key) return null;
    const hl = highlights.find((h) => h.id === key);
    const range = layer?.rangeOf(key, surfaceOf(doc));
    return hl && range ? { hl, range } : null;
  }

  /** The illustration whose marker is under a point (markers sit above
   *  the marks in the layer's hit test). */
  function illustrationAt(x: number, y: number, doc: Document) {
    const key = layer?.hitTest(x, y, surfaceOf(doc));
    if (!key?.startsWith(ILLUSTRATION_KEY)) return null;
    const id = key.slice(ILLUSTRATION_KEY.length);
    return illustrations.find((ill) => ill.id === id) ?? null;
  }

  // Scroll wheel / trackpad paging on desktop: one page per gesture
  // (debounced — a trackpad fling sends dozens of events). Horizontal
  // deltas follow the book's reading direction.
  let wheelAt = 0;
  const WHEEL_DEBOUNCE_MS = 300;
  function handleWheel(e: WheelEvent) {
    const c = core;
    // (A scrolled book is the browser's to scroll.)
    if (!c || c.scrolled) return;
    e.preventDefault();
    const now = Date.now();
    if (now - wheelAt < WHEEL_DEBOUNCE_MS) return;
    wheelAt = now;
    const leftward = c.advancesLeftward();
    const nextByX = leftward ? e.deltaX < 0 : e.deltaX > 0;
    const prevByX = leftward ? e.deltaX > 0 : e.deltaX < 0;
    if (e.deltaY > 0 || nextByX) goNext();
    else if (e.deltaY < 0 || prevByX) goPrev();
  }

  // A long press (touch or mouse) on a picture opens it full-screen, as
  // the current reader does; the click that follows the release must not
  // turn the page under the viewer.
  let zoomImageSrc = $state<string | null>(null);
  let imageZoomAt = 0;
  const IMAGE_HOLD_MS = 500;

  function imageSrcOf(target: EventTarget | null, doc: Document) {
    const el = target as Element | null;
    if (!el || typeof el.closest !== "function") return null;
    const img = el.closest("img");
    if (img) return (img as HTMLImageElement).src || null;
    // SVG-wrapped art: the <image> itself or anywhere on its <svg>.
    const image =
      el.closest("image") ?? el.closest("svg")?.querySelector("image");
    if (!image) return null;
    const href =
      image.getAttribute("href") ??
      image.getAttributeNS("http://www.w3.org/1999/xlink", "href");
    if (!href) return null;
    try {
      return new URL(href, doc.baseURI).href;
    } catch {
      return null;
    }
  }

  /** A point the gesture layer reports in the coordinates of `doc` (a
   *  section document in its frame, or the page around it), in the
   *  reader's container. */
  function inContainer(
    doc: Document | null,
    clientX: number,
    clientY: number,
  ): { x: number; y: number } | null {
    if (!container) return null;
    const box = container.getBoundingClientRect();
    const frame = doc?.defaultView?.frameElement;
    const at = frame ? frame.getBoundingClientRect() : { left: 0, top: 0 };
    return { x: at.left + clientX - box.left, y: at.top + clientY - box.top };
  }

  function swipeCallbacks(c: ReaderCore, doc: Document | null = null) {
    return {
      // Finger moving left pulls in the page on the right. (Over a
      // scrolled book a finger scrolls, sideways as any other way.)
      onswipeleft: () => {
        if (!c.scrolled) turn("right");
      },
      onswiperight: () => {
        if (!c.scrolled) turn("left");
      },
      // In the slide mode the page follows the finger (the core has the
      // sheets; in the other modes it declines and the release is a
      // threshold swipe). Where the slide has nothing to show — the first
      // and the last page — it declines the release too, so the swipe
      // still reaches turn() and the end of the book.
      onswipemove: (
        dx: number,
        dy: number,
        clientX?: number,
        clientY?: number,
      ) => {
        // (The curl holds the sheet by the corner nearer the finger.)
        const at =
          clientX == null || clientY == null
            ? null
            : inContainer(doc, clientX, clientY);
        if (!c.dragBy(dx, dy, at)) return;
        dismissMenu();
        showFootnote = false;
      },
      onswipeend: (vx: number) => c.dragEnd(vx),
      onswipecancel: () => c.dragCancel(),
    };
  }

  /** The strips whose scrolling the menu already follows. */
  const followed = new WeakSet<HTMLElement>();

  function attachGestures(doc: Document) {
    const win = doc.defaultView;
    if (!win) return;
    const c = core;
    if (!c) return;

    let holdTimer: ReturnType<typeof setTimeout> | null = null;
    const cancelHold = () => {
      if (holdTimer) clearTimeout(holdTimer);
      holdTimer = null;
    };
    const startHold = (target: EventTarget | null) => {
      const src = imageSrcOf(target, doc);
      if (!src) return;
      cancelHold();
      holdTimer = setTimeout(() => {
        holdTimer = null;
        imageZoomAt = Date.now();
        dismissMenu();
        zoomImageSrc = src;
      }, IMAGE_HOLD_MS);
    };
    doc.addEventListener("touchstart", (e) => startHold(e.target), {
      passive: true,
    });
    doc.addEventListener("touchmove", cancelHold, { passive: true });
    doc.addEventListener("touchend", cancelHold);
    doc.addEventListener("touchcancel", cancelHold);
    doc.addEventListener("mousedown", (e) => startHold(e.target));
    doc.addEventListener("mousemove", cancelHold);
    doc.addEventListener("mouseup", cancelHold);

    // The click that follows a touch (or a mouse click): a long-press
    // selection's residue is swallowed upstream (capture listener in
    // ios-touch-selection); what reaches here is a deliberate tap — open
    // the menu on a saved highlight, dismiss the menu, or act on its zone.
    doc.addEventListener("click", (e: MouseEvent) => {
      const now = Date.now();
      if (now - menuShownAt < 500 || now - menuDismissedAt < 700) return;
      if (now - imageZoomAt < 700) return;
      if (hasLiveSelection(win)) return;
      const ill = illustrationAt(e.clientX, e.clientY, doc);
      if (ill) {
        // A generating one is a wait cursor, not a target.
        dismissMenu();
        if (ill.status === "completed") onillustrationclick?.(ill);
        return;
      }
      const hit = highlightAt(e.clientX, e.clientY, doc);
      if (hit) {
        showMenuFor(doc, hit.range, hit.hl.text, hit.hl);
        return;
      }
      if (showMenu) {
        dismissMenu();
        return;
      }
      if ((e.target as Element | null)?.closest?.("a[href]")) return;
      const zone = tapZone(e.clientX, win.frameElement);
      if (zone === "middle") ontap?.();
      else turn(zone);
    });

    // (On the scroll strip the same listeners hear the same gestures;
    // what they may not do there is page — see swipeCallbacks — or take
    // the wheel, which is the browser's to scroll with.)
    const scrolled = c.scrolled;
    if (scrolled && c.strip && !followed.has(c.strip.scroller)) {
      followed.add(c.strip.scroller);
      c.strip.scroller.addEventListener("scroll", followMenu, {
        passive: true,
      });
    }

    const swipe = swipeCallbacks(c, doc);

    if (isIOSDevice()) {
      setupIOSTouchSelection(doc, win, {
        ...swipe,
        onselect: (range, text) => showMenuFor(doc, range, text),
        ontapdismiss: () => {
          if (Date.now() - menuShownAt < 500) return;
          dismissMenu();
        },
        isMenuVisible: () => showMenu,
        getSelectionTint: selectionTint,
        // A long press selects and its drag draws the selection out: the
        // strip must not follow that finger as it follows any other.
        onselectstart: () => core?.strip?.hold(true),
        onselectend: () => core?.strip?.hold(false),
      });
    } else {
      setupSwipeNavigation(doc, win, {
        ...swipe,
        ontap: () => setTimeout(() => tryShowMenuFromSelection(doc, win), 300),
      });
      doc.addEventListener("mouseup", () =>
        setTimeout(() => tryShowMenuFromSelection(doc, win), 0),
      );
      if (!scrolled)
        doc.addEventListener("wheel", handleWheel, { passive: false });
      // Saved highlights and illustration markers are click targets: say
      // so with the cursor (a generating illustration says "wait").
      doc.addEventListener("mousemove", (e: MouseEvent) => {
        if (!doc.body) return;
        const ill = illustrationAt(e.clientX, e.clientY, doc);
        const over =
          ill || !!layer?.hitTest(e.clientX, e.clientY, surfaceOf(doc));
        doc.body.style.cursor = !over
          ? ""
          : ill && ill.status !== "completed"
            ? "wait"
            : "pointer";
      });
    }
  }

  function handleLoad({ doc }: { doc: Document }) {
    doc.addEventListener("keydown", handleKey);
    // Synchronous on purpose: the paginator fires load before it renders
    // the section, so a writing-mode flip lands in the grid ahead of the
    // first layout instead of a render later.
    vertical = !!core?.vertical;
    pushLayout();
    leadBookFonts(doc);
    markLatinText(doc);
    if (core?.vertical) pinVerticalPunctuation(doc);
    routeLegacyMing(doc);
    ondirection?.(!!core?.advancesLeftward(), vertical);
    onwritingmodeoffer?.(!!core?.offersWritingMode());
    onfixedlayout?.(core?.book?.rendition?.layout === "pre-paginated");
    onlanguage?.(core?.language ?? null);
    attachGestures(doc);
  }

  /** A section for one of the slide's ghosts — the inert renderings of
   *  the pages a turn away. It must look as the live one will: the layout
   *  for its own writing mode before it is laid out, and what handleLoad
   *  does to a section's look. No gestures, no keys: it is not read. */
  function handleGhostLoad({
    doc,
    vertical: isVertical,
  }: {
    doc: Document;
    vertical: boolean;
  }) {
    core?.setGhostLayout(layoutFor);
    leadBookFonts(doc);
    markLatinText(doc);
    if (isVertical) pinVerticalPunctuation(doc);
    routeLegacyMing(doc);
    // The live document gets this from the gesture layer.
    if (isIOSDevice()) blockScripts(doc);
  }

  // ------------------------------------------------------------ lifecycle

  onMount(async () => {
    try {
      lastHighlightRaw = localStorage.getItem(HIGHLIGHT_STYLE_KEY) ?? "yellow";
    } catch {
      // storage unavailable: the default stands
    }
    // Dynamic import: the paginator registers a custom element at module
    // evaluation, which has no meaning during SSR.
    const { ReaderCore } = await import("#lib/reader/core.ts");
    if (destroyed) return;
    const c = new ReaderCore(container, {
      onload: handleLoad,
      onrelocate: handleRelocate,
      // The scroll strip has a section per mounted chapter, each as much
      // the reader's as the next; the paginator has the one on screen.
      onoverlayer: ({ doc, index, overlayer }) =>
        core?.scrolled
          ? layer?.attachPage(overlayer, doc, index)
          : layer?.attach(overlayer, doc, index),
      onsectiongone: ({ doc }) => {
        if (selectedDoc === doc) dismissMenu();
        layer?.detachPage(doc);
      },
      onlink: handleLink,
      onpending: handlePending,
      onloadfail: handleLoadFail,
      // The chapter the strip was stuck on has joined by itself.
      onloadrecover: clearFailure,
      // The strip laid its chapters out again under an open menu.
      onreflow: followMenu,
      onavailable: () => (availability += 1),
      onghostload: handleGhostLoad,
      // Saved highlights and illustration markers ride along on every
      // ghost's overlayer: a mark must not vanish while its page slides.
      onghostoverlayer: (detail, ghost) => {
        if (detail && ghost)
          layer?.attachMirror(
            detail.overlayer,
            detail.doc,
            detail.index,
            ghost,
          );
        else layer?.detachMirror(ghost);
      },
    });
    // The page's own document hears a swipe that starts on it. One that
    // starts beside it — in the gutters the paginator keeps around the
    // document, or anywhere at all while a slide is finishing and the
    // page takes no touches — lands here.
    setupSwipeNavigation(container, window, swipeCallbacks(c));
    core = c;
    layer = new AnnotationLayer((cfi) => c.resolve(cfi));
    // Debug handle — the only way e2e probes and a device Web Inspector
    // reach engine internals. The slide's ghost is `core.ghost`; `paginator` and getContents() are
    // always the live section.
    (window as unknown as { __beepubReaderNG?: unknown }).__beepubReaderNG = {
      core: c,
      paginator: c.paginator,
      annotations: layer,
    };
    try {
      const payload = await source.openBook(bookId);
      streamed = payload.kind === "stream";
      const { loaderFromPayload } =
        await import("#lib/reader/loaders/index.ts");
      const loader = await loaderFromPayload(payload);
      // The list loads alongside the book; a failure leaves the page
      // readable without marks rather than blocking it.
      const listing = sync.listHighlights(bookId).catch((e: unknown) => {
        console.error(e);
        return [] as HighlightOut[];
      });
      const illustrationListing: Promise<IllustrationOut[]> = aiBookId
        ? booksApi.getIllustrations(aiBookId).catch(() => [])
        : Promise.resolve([]);
      pushLayout(c);
      c.setPageColor(darkMode ? PAGE_DARK : PAGE_LIGHT);
      c.setPageTurn(pageTurn);
      // Before anything renders: recorded only, the first section is
      // loaded in this mode.
      void c.setWritingMode(writingMode);
      c.setStyles(styles());
      const [book, saved] = await Promise.all([
        // (A book that is on the device whole has no text left to bring.)
        // The section sizes settle a CJK book's writing mode: the route
        // has waited for them, bounded.
        c.load(loader, { crawl: streamed, sectionWeights }),
        loadSavedProgress(),
      ]);
      if (destroyed) return;
      onscrolled?.(c.scrolled);
      onbook?.(book);
      if (claim && (await claim(book, loader))) {
        // (Another reader has the book: nothing here is scrolled.)
        onscrolled?.(false);
        return;
      }
      if (destroyed) return;
      // Before the first relocation, so the restore already reports the
      // chapter it lands in.
      tocEntries = flattenToc(book, book.toc);
      tocVersion += 1;
      ontoc?.(book.toc ?? []);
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
      await restorePosition(c, saved);
      if (destroyed) return;
      onready?.();
      onticks?.(sectionTickPercents(progressWeights()));
      progressTimer = setInterval(
        () => void saveProgress(false),
        PROGRESS_SAVE_INTERVAL_MS,
      );
      window.addEventListener("beforeunload", handleBeforeUnload);
      void resolveKosyncMarker();
      const list = await listing;
      if (destroyed) return;
      applyHighlights(list);
      void healHighlights();
      const ills = await illustrationListing;
      if (destroyed) return;
      if (ills.length > 0) applyIllustrations(ills);
    } catch (e) {
      console.error(e);
      onerror?.(e instanceof Error ? e : new Error(String(e)));
    }
  });

  // Settings flow one way: props → CSS/attributes → the paginator's own
  // ResizeObserver / attributeChangedCallback re-render and re-anchor.
  $effect(() => {
    const css = styles();
    core?.setStyles(css);
  });
  $effect(() => {
    // Tracked: the two gutters and the writing mode, and what the
    // vertical measure is counted in.
    void marginX;
    void marginY;
    void vertical;
    void fontSize;
    void lineHeight;
    void letterSpacing;
    void fullPage;
    pushLayout();
  });
  $effect(() => {
    const color = darkMode ? PAGE_DARK : PAGE_LIGHT;
    core?.setPageColor(color);
  });
  $effect(() => {
    const mode = pageTurn;
    core?.setPageTurn(mode);
    onscrolled?.(!!core?.scrolled);
  });
  $effect(() => {
    const mode = writingMode;
    const c = core;
    if (!c || mode === c.writingMode) return;
    untrack(() => void switchWritingMode(c, mode));
  });

  onDestroy(() => {
    destroyed = true;
    if (progressTimer) clearInterval(progressTimer);
    if (saveDebounceTimer) clearTimeout(saveDebounceTimer);
    if (flashTimer) clearTimeout(flashTimer);
    if (spinnerTimer) clearTimeout(spinnerTimer);
    window.removeEventListener("beforeunload", handleBeforeUnload);
    void saveProgress(false);
    healAbort?.abort();
    layer?.detach();
    layer = null;
    core?.destroy();
    core = null;
  });

  export function prev() {
    goPrev();
  }
  export function next() {
    goNext();
  }
  export function goTo(target: NavInput) {
    dismissMenu();
    return core?.goTo(target);
  }
  export function getCore(): ReaderCore | null {
    return core;
  }
</script>

<svelte:window onkeydown={handleKey} />

<div
  bind:this={wrapper}
  data-testid="book-reader"
  class="relative h-full w-full"
  style="-webkit-touch-callout: none; -webkit-user-select: none; user-select: none;"
>
  <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
  <!-- relative + clipped + its own stacking context: in the slide mode
       two paginators are layered here and one of them slides out past
       the edge. -->
  <div
    bind:this={container}
    class="relative isolate h-full w-full overflow-hidden"
    onclick={handleMarginClick}
  ></div>

  {#if showSpinner}
    <!-- A chapter is on its way and has been for a moment. Over the
         page, taking no room and no touches. -->
    <div
      class="pointer-events-none absolute inset-0 z-10 flex items-center justify-center"
      data-testid="reader-pending"
    >
      <Spinner
        size="sm"
        class="opacity-70 {darkMode ? 'border-ink-500' : 'border-ink-300'}"
      />
    </div>
  {/if}

  {#if showMenu}
    <div
      bind:this={menuEl}
      data-testid="highlight-menu"
      class="absolute z-20 transform -translate-x-1/2 -translate-y-full"
      style="left: {menuX}px; top: {menuY}px;"
    >
      <HighlightMenu
        hasExisting={!!existingHighlight}
        activeRaw={existingHighlight?.color ?? lastHighlightRaw}
        {showAi}
        {offline}
        onhighlight={handleHighlight}
        onrestyle={handleRestyle}
        onnote={handleNote}
        onremove={handleRemoveHighlight}
        oncopy={handleCopy}
        onshare={handleShare}
        onillustrate={onillustrate ? handleIllustrate : undefined}
        oncompanion={handleCompanion}
      />
    </div>
  {/if}

  {#if showFootnote}
    <FootnotePopup
      content={footnoteContent}
      {darkMode}
      {fontSize}
      isRtl={vertical}
      sourcePath={footnoteSourcePath}
      onclose={() => (showFootnote = false)}
      onnavigate={(href) => void displayCfi(href)}
    />
  {/if}

  {#if noteEditorHighlight}
    <HighlightNoteEditor
      note={noteEditorHighlight.note ?? ""}
      text={noteEditorHighlight.text}
      {darkMode}
      onsave={handleNoteSave}
      onclose={() => (noteEditorHighlight = null)}
    />
  {/if}

  {#if zoomImageSrc}
    <ImageViewer
      src={zoomImageSrc}
      {darkMode}
      onclose={() => (zoomImageSrc = null)}
    />
  {/if}
</div>
