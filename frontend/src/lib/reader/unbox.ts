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
 * first layout. Only inline styles are written, so every CFI reads the
 * section as before.
 */

/** A box with less text than this fits a page, and is left as the book
 *  made it: a dropped capital, a badge, a caption over a picture. Counted
 *  with the source's own line breaks and indents. */
const LONG_TEXT = 200;

const SKIP = new Set(["style", "script", "svg", "math"]);

export function openBoxes(doc: Document) {
  const win = doc.defaultView;
  if (!win) return;
  const mode = win.getComputedStyle(doc.body).writingMode;

  const visit = (el: Element) => {
    if (SKIP.has(el.localName)) return;
    if ((el.textContent?.length ?? 0) < LONG_TEXT) return;
    if (el instanceof win.HTMLElement) open(el, win.getComputedStyle(el), mode);
    for (const child of Array.from(el.children)) visit(child);
  };
  visit(doc.body);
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
    // Code scrolled sideways: its long lines wrap instead of running on
    // over the next page.
    if (style.whiteSpace === "pre") set("white-space", "pre-wrap");
  }
}
