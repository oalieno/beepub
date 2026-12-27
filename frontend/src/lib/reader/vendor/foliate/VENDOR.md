# Vendored: foliate-js (subset)

- Upstream: https://github.com/johnfactotum/foliate-js
- Pinned commit: `78914aef4466eb960965702401634c2cb348e9b1` (2026-05-01,
  "Use original hrefs for external links and add isExternal in fb2.js (#129)")
- License: MIT — see `LICENSE` in this directory (verbatim copy of upstream).
  Copyright (c) 2022 John Factotum.

## Files taken

| File | Upstream lines | Role |
|---|---|---|
| `paginator.js` | 1130 | Renderer: `View` (one iframe's geometry) + `<foliate-paginator>` element |
| `epub.js` | 1083 | EPUB parser → `book` contract; takes a `{ loadText, loadBlob, getSize, sha1? }` loader |
| `epubcfi.js` | 349 | CFI parse / compare / fromRange / toRange |
| `overlayer.js` | 175 | SVG overlay layer for highlights (add / remove / redraw / hitTest) |
| `search.js` | 130 | In-book text search: `searchMatcher` (Intl.Segmenter / collator matching, excerpts) |
| `text-walker.js` | 43 | Text-node walker that turns match offsets back into Ranges |

Deliberately not taken: `view.js` (glue; replaced by `../../core.ts`), `reader.js` and `ui/`,
`mobi.js` / `fb2.js` / `comic-book.js` / `pdf.js` (formats are handled server-side),
`vendor/zip.js` (local books use the existing `jszip` dependency), `tts.js`, `dict.js`,
`opds.js`, `progress.js`, `footnotes.js` (its noteref/backlink heuristics are
re-implemented in `BookReader.svelte` against the pristine section document).
`fixed-layout.js` may be added later; record it here when it is.

## Rules

1. The initial import is byte-identical to upstream at the pinned commit.
2. This directory is excluded from Prettier (`.prettierignore`) and from
   `svelte-check` (`tsconfig.json` `exclude`) so local edits stay reviewable
   against upstream: `diff <upstream>/<file> <this dir>/<file>`.
3. Every local modification adds one line to the changelog below
   (date · file · what · why). Keep the sizing core of `paginator.js`
   (`#beforeRender` / `columnize` / `expand` / `#scrollToAnchor`) untouched
   unless the changelog line explains why.
4. Pulling an upstream fix: diff upstream between the pinned commit and the
   fix, port by hand, then bump the pinned commit here.

## Changelog

- 2026-09-03 · all · initial import of the four files above, unmodified.
- 2026-09-03 · paginator.js · `attributeChangedCallback`: `gap` and `margin` call `render()` like `max-inline-size` · under a max-size cap the container does not resize, so the observer never applied the new value (found by the G0 probe on a 900px viewport).
- 2026-09-03 · paginator.js · removed `#onTouchStart/Move/End`, their listener registration and the `#touchState`/`#touchScrolled` fields · gestures are the integration layer's (tap zones, swipe, iOS long-press selection arbitration); `scrollBy()`/`snap()` stay public for the finger-follow page-turn mode.
- 2026-09-05 · paginator.js · `#beforeRender`: a `gap` given in px is used as-is (the `%` form keeps the evening-out transform) · the settings sheet sets margins in px; a % of the container would need re-pushing on every container resize.
- 2026-09-05 · paginator.js · host CSS: in `.vertical` the grid swaps axes — gap (inline padding) on the rows, margin (block outer margin) on the columns; `#container`/`#header`/`#footer` placed accordingly (scrolled flow untouched) · upstream keeps margin on the rows in every writing mode (for running heads, which BeePub does not use), so a vertical book's top/bottom gutter was margin + gap/2 and its sides gap/2 only; now "top/bottom" and "left/right" map to one engine value each in both writing modes. CSS only — `columnize`/`expand`/`#scrollToAnchor` untouched; paged-mode scroll math never reads the margin, so which tracks bound the container does not matter to it.
- 2026-09-05 · search.js, text-walker.js · added, unmodified (upstream at the pinned commit) · in-book search for read-ng (G2 ⑤); `ReaderCore.search()` replaces the `view.js` glue around them.
- 2026-10-04 · paginator.js · added `reload(anchor, styles)` next to `goTo` · the per-book writing-direction override changes the body's writing mode through the injected styles, and the View reads writing mode/direction once at load; `#goTo` to the current index does not load again. Unloads before loading (the Loader would otherwise revoke the live blob URL on a repeated reload) and hands the new styles to the new document only. Sizing core untouched.
- 2026-10-04 · epub.js · `resolveCFI(cfi, filter)` (both the `Resources` method and the `EPUB` passthrough) hands an optional node filter to `CFI.toRange` · a book forced vertical gets its short digit runs wrapped in `<beepub-tcy>` in the rendered document (`../../tcy.ts`); `epubcfi.js` already takes a filter that makes such an element transparent (SKIP: children indexed as the parent's, adjacent text nodes merged with running offsets), `resolveCFI` just had no way to pass one. `ReaderCore.load` binds the filter, so every resolved CFI reads a wrapped section exactly as the untouched one. `epubcfi.js` itself is unmodified.
- 2026-10-05 · paginator.js · `setImageSize`: in vertical writing an image's `max-width` is the container width, no longer minus `margin * 2` · since the 09-05 axis swap the vertical container already sits inside the side margins, so they were subtracted twice: a full-page illustration came out a margin narrower than its page, flush right, with a line of text squeezed in beside it. The horizontal branch and the sizing core are untouched.
- 2026-10-06 · paginator.js · `#turnPage`: the 100ms pause that follows a page turn is skipped while the host carries the `no-turn-lock` attribute · the slide page turn (`../../slide.ts`) animates the turn itself on two layers and only then has the paginator jump; a turn asked for mid-slide ends the slide early and follows at once, and the pause would silently drop that second `next()`. The core sets the attribute only in the slide mode, so the fade keeps the lock its queueing is built on. `scrollBy()`/`snap()` and the `animated` attribute are no longer used by BeePub (the old finger-follow push); they stay as upstream wrote them. Sizing core untouched.
- 2026-10-06 · paginator.js · `destroy()`: `this.#view?.destroy()` · a paginator taken down before its first section has loaded (the slide's second rendering, replaced by a writing-mode switch or a mode toggle right after opening) has no view yet; the call threw and the `prefers-color-scheme` listener registered in the constructor was never removed. Nothing else in `destroy()` changes.
- 2026-10-06 · paginator.js · `#display`: returns at once when the awaited load yields no index (the `{}` that `#goTo`/`reload` substitute for a section that failed to load) · it went on to set `#index = undefined` and scroll the old view, reporting a relocation with no section: every position, the chapter name and the percentage (NaN) derived from it were wrong, a `/6/NaN` CFI was saved as the reading position, and no later turn could leave the section. The core loads a destination's section before it asks the live paginator for it, so there this is the floor under that; the slide's ghosts (`../../slide.ts`) rely on it directly — a ghost still in its old section after a `goTo` is one whose section failed to load. Sizing core untouched.
- 2026-10-12 · paginator.js · `getVisibleRange` is exported (no change to it) · the scroll strip (`../../strip.ts`, the "scroll" page-turn mode's renderer) lays chapters out itself and reports the reader's place as the text at the screen's leading edge; reading that text with the paginator's own walk keeps the two modes' positions (and the CFIs saved from them) the same shape.
- 2026-10-19 · epub.js · `Resources.getItemByHref` and `Loader.loadHref` fall back to a case-insensitive match · books made on case-insensitive file systems link `../Style/a.css` while the OPF lists `style/a.css` (a real store EPUB did); the exact lookup missed, the link was left relative to a blob: document and the book's stylesheet was silently lost. Exact matches still win; the local loader (`../../loaders/local.ts`) and the server's content endpoint fold case the same way when fetching.
- 2026-12-12 · paginator.js · `open()`: the replacement of `vw`/`vh` by the window's size in px is gone; `columnize` sets two custom properties on the section's root, `--beepub-vw` / `--beepub-vh`, a hundredth of the page's text area each way · the window is not the page: the line is capped at 720px, so in a wide window a book's `min-width: 90vw` was wider than its page and the line centred in it was cut by the page's edge (and the px stayed those of the window the book was opened in). `../../page-units.ts` turns every such length into a multiple of the two, in the stylesheets and in the documents' own CSS, which upstream left alone. The sizing core reads neither property; its own numbers are unchanged.
- 2026-12-12 · paginator.js · the view's content range ends at the last thing there is to see (`selectInk`) rather than at the end of the body · empty paragraphs, line breaks and hidden text at the end of a chapter made one more page with nothing on it (some 20 of 202 sampled books). For that range `expand()` adds, in vertical writing too, the pages before its first rect: without it a chapter whose first page is empty lost its last one.
- 2026-12-12 · paginator.js · `setImageSize`: a picture's limit leaves room for the padding, border and margin of the blocks it is in, and in vertical writing for the half line beside its baseline (`frameOf`, at most 40% of the page) · a picture as large as the page did not fit with them and was moved to the next page, leaving an empty one before it.
- 2026-12-12 · paginator.js · `setImageSize` reads the book's own limits once per picture (`limitsOf`) · it read back the px it had written itself: a section first laid out horizontally and then vertically kept the horizontal page's height as the picture's limit, and a cover taller than the page was cut in two.
- 2026-12-26 · paginator.js · the section's iframe takes its `sandbox` from `../../frame-sandbox.ts` · upstream always allows scripts, for a WebKit bug that keeps the reader's own listeners from being called; every other browser now gets a frame in which a book's script cannot run at all. Sizing core untouched.
- 2026-12-26 · paginator.js · the injected styles are set in `#display`'s `afterLoad` (they were in `#goTo`'s and `reload`'s `onLoad`), and `View.load` waits for them (`../../styles-in-force.ts`) before the `load` event and `getDirection` · WebKit may take a new `<style>` a frame or two late; a section forced vertical was then read as horizontal and laid out so. Where the styles are in force at once (every other browser) all of it still happens in the one task. `expand()` does nothing before the first layout, which the wait now puts after `fonts.ready`. The rest of the sizing core is untouched.
- 2026-12-26 · paginator.js · `View.load` asks the host's `directionOf(doc)` which way the section runs, and reads the section's styles itself (`getDirection`) only where the host has none · the core, the paginator and the scroll strip each read the writing mode off the page, at different moments; one that read before the reader's styles were in force laid the section out the other way from the rest. It is decided in one place now (`../../direction.ts`, `ReaderCore.directionOf`). Sizing core untouched.
