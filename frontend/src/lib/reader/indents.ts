/**
 * Hanging first lines that would hang off the page.
 *
 * A negative `text-indent` sets the first line out to the left of the
 * rest (a list of sources, "Chapter 3  Its name"), and belongs with a
 * margin or padding of the same size to hang into. Books lose that
 * margin on their way through a converter; the first words are then past
 * the page's edge, half cut or gone. The paragraph is given the room
 * that is missing.
 *
 * Only inline styles of the rendered copy are written (every CFI reads
 * the section as before), in em, so they follow the reader's text size.
 */

function setsNegativeIndent(rules: CSSRuleList): boolean {
  for (const rule of Array.from(rules)) {
    const { style, cssRules } = rule as CSSStyleRule & CSSGroupingRule;
    if (style?.textIndent?.startsWith("-")) return true;
    if (cssRules?.length && setsNegativeIndent(cssRules)) return true;
    const sheet = (rule as CSSImportRule).styleSheet;
    if (sheet && setsNegativeIndent(sheet.cssRules)) return true;
  }
  return false;
}

/** Most books hang nothing, and their paragraphs need no looking at. */
function hangsAny(doc: Document): boolean {
  for (const sheet of Array.from(doc.styleSheets)) {
    try {
      if (setsNegativeIndent(sheet.cssRules)) return true;
    } catch {
      // A stylesheet that cannot be read is not one of the book's own.
    }
  }
  return !!doc.querySelector('[style*="text-indent" i]');
}

const BLOCKS = "p, div, li, dt, dd, h1, h2, h3, h4, h5, h6, blockquote, td";

export function keepHangingIndents(doc: Document) {
  const win = doc.defaultView;
  if (!win || !hangsAny(doc)) return;
  const px = (value: string) => parseFloat(value) || 0;

  for (const el of Array.from(doc.body.querySelectorAll<HTMLElement>(BLOCKS))) {
    // The indent is inherited; it moves text where a line of it begins.
    const first = Array.from(el.childNodes).find(
      (n) => n.nodeType !== 8 && /\S/.test(n.textContent ?? ""),
    );
    if (!first) continue;
    if (first.nodeType === 1) {
      const { display } = win.getComputedStyle(first as Element);
      if (!display.startsWith("inline") && display !== "contents") continue;
    }
    const style = win.getComputedStyle(el);
    if (!style.textIndent.startsWith("-") || style.textIndent.endsWith("%"))
      continue;
    let room = 0;
    for (let at: Element | null = el; at && at !== doc.body;) {
      const s = at === el ? style : win.getComputedStyle(at);
      room +=
        px(s.paddingInlineStart) +
        px(s.borderInlineStartWidth) +
        px(s.marginInlineStart);
      // A cell, or a box taken out of the flow, begins at a place of its
      // own: what is outside it says nothing.
      if (/^table-cell$/.test(s.display) || /absolute|fixed/.test(s.position))
        break;
      at = at.parentElement;
    }
    const missing = -px(style.textIndent) - Math.max(0, room);
    const size = px(style.fontSize);
    if (missing < 0.5 || !size) continue;
    const padding = (px(style.paddingInlineStart) + missing) / size;
    el.style.setProperty(
      "padding-inline-start",
      `${padding.toFixed(3)}em`,
      "important",
    );
  }
}
