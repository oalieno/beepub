/**
 * Boxes a page cannot break.
 *
 * The pages are columns, and a browser will not carry some boxes over
 * from one column to the next: one that scrolls or hides its overflow
 * (Chromium: any; WebKit: one with a height), and an inline-block. All
 * of such a box stays in the column it begins in. Books wrap a whole
 * chapter in one (`.main { overflow: hidden }`, a habit of web-reader
 * exports): the chapter was then one page, cut off at its foot, and the
 * next turn went to the next chapter.
 *
 * The rendered copy of each section has those boxes opened before its
 * first layout, and with them two more things a page cannot hold: a body
 * taken out of the flow, and code kept on lines wider than the page. Only
 * inline styles are written, so every CFI reads the section as before.
 */

/** A box with less text than this fits a page, and is left as the book
 *  made it: a dropped capital, a badge, a caption over a picture. Counted
 *  with the source's own line breaks and indents. */
const LONG_TEXT = 200;

/** A line of code no longer than this fits any page. */
const SHORT_LINE = 20;

const SKIP = new Set(["style", "script", "svg", "math"]);

export function openBoxes(doc: Document) {
  const win = doc.defaultView;
  if (!win) return;
  const body = win.getComputedStyle(doc.body);
  const mode = body.writingMode;
  if (body.position === "absolute" || body.position === "fixed")
    settleBody(doc.body);
  wrapCode(doc, win);

  const visit = (el: Element) => {
    if (SKIP.has(el.localName)) return;
    if ((el.textContent?.length ?? 0) < LONG_TEXT) return;
    if (el instanceof win.HTMLElement) open(el, win.getComputedStyle(el), mode);
    for (const child of Array.from(el.children)) visit(child);
  };
  visit(doc.body);
}

/** Out of the flow a body is measured against its frame, which is as wide
 *  as all of the section's pages: `width: 100%` (the covers of web-reader
 *  exports) put a picture in the middle of two pages, half on each. */
function settleBody(body: HTMLElement) {
  body.style.setProperty("position", "relative", "important");
  body.style.setProperty("inset", "auto", "important");
}

/** Code is broken where a line does not fit. Books keep its lines whole to
 *  be scrolled sideways; on a page the rest of the line is lost. (What fits
 *  cannot be measured yet, and changes with the size of the type.) */
function wrapCode(doc: Document, win: Window) {
  for (const el of Array.from(
    doc.querySelectorAll<HTMLElement>("pre, pre code"),
  )) {
    const lines = (el.textContent ?? "").split("\n");
    if (!lines.some((line) => line.length > SHORT_LINE)) continue;
    if (win.getComputedStyle(el).whiteSpace === "pre")
      el.style.setProperty("white-space", "pre-wrap", "important");
    el.style.setProperty("overflow-wrap", "anywhere", "important");
  }
}

function open(el: HTMLElement, style: CSSStyleDeclaration, mode: string) {
  const overflow = [style.overflowX, style.overflowY];
  const scrolls = overflow.some((v) => v === "auto" || v === "scroll");
  const boxed = scrolls || overflow.includes("hidden");
  const inline = style.display === "inline-block";
  if (!boxed && !inline) return;
  // Out of the flow there is no next page to go to; set across the page's
  // own lines, no box breaks, whatever its overflow.
  if (style.position === "absolute" || style.position === "fixed") return;
  if (style.writingMode !== mode) return;

  const set = (name: string, value: string) =>
    el.style.setProperty(name, value, "important");
  // (flow-root: what the box did for the floats and margins inside it, it
  // still does.)
  if (inline || style.display === "block") set("display", "flow-root");
  if (!boxed) return;
  set("overflow", "visible");
  // A box made to scroll was expected to hold more than its height, and
  // what follows it must come after all of that.
  if (scrolls) {
    set("height", "auto");
    set("max-height", "none");
    // Lines scrolled sideways wrap instead of running on over the next
    // page.
    if (style.whiteSpace === "pre") set("white-space", "pre-wrap");
  }
}
