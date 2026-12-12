/**
 * The book's viewport units, measured against the page.
 *
 * A book that sets a box `min-width: 90vw; min-height: 95vh` means the
 * page it is read on. Here the window is neither: text is capped at a
 * readable line, so in a wide window 90vw was wider than the page, and a
 * line centred in it was cut in two by the page's edge. (The frame a
 * section is laid out in is no measure either: it is as wide as all of
 * the section's pages together.)
 *
 * Every such length in the book's CSS becomes a multiple of two custom
 * properties, a hundredth of the page's text area each way. Whoever lays
 * a section out sets them on its root (the paginator's `columnize`, the
 * strip's layout sheet), so they follow the window and the settings.
 */

export const PAGE_WIDTH_UNIT = "--beepub-vw";
export const PAGE_HEIGHT_UNIT = "--beepub-vh";

const W = `var(${PAGE_WIDTH_UNIT}, 1vw)`;
const H = `var(${PAGE_HEIGHT_UNIT}, 1vh)`;
const UNITS: Record<string, string> = {
  vw: W,
  vh: H,
  vmin: `min(${W}, ${H})`,
  vmax: `max(${W}, ${H})`,
};

/** A number and its unit, standing by itself: not the end of a name
 *  (`.mt-5vh`), nor inside an encoded font. */
const LENGTH =
  /(?<![\w.#/+-])([+-]?(?:\d+\.?\d*|\.\d+))[sld]?(vw|vh|vmin|vmax)(?![\w/+=-])/gi;

export function pageUnits(css: string): string {
  return css.replace(
    LENGTH,
    (_, n: string, unit: string) =>
      `calc(${UNITS[unit.toLowerCase()]} * ${Number(n)})`,
  );
}

/** The same for the CSS a document carries itself: its `<style>`
 *  elements and `style` attributes. */
export function pageUnitsInline(html: string): string {
  return html
    .replace(
      /(<style\b[^>]*>)([\s\S]*?)(<\/style>)/gi,
      (_, open: string, css: string, close: string) =>
        open + pageUnits(css) + close,
    )
    .replace(
      /(<[^<>]*\sstyle=)("[^"]*"|'[^']*')/gi,
      (_, before: string, value: string) => before + pageUnits(value),
    );
}

interface TransformDetail {
  data: string | Blob | Promise<string | Blob>;
  type: string | Promise<string>;
}

/** Every stylesheet and document the book hands to the page. */
export function measureByPage(transformTarget: EventTarget | undefined) {
  transformTarget?.addEventListener("data", (event) => {
    const detail = (event as CustomEvent<TransformDetail>).detail;
    const data = detail.data;
    detail.data = Promise.resolve(detail.type).then(async (type) => {
      const file = await data;
      if (typeof file !== "string") return file;
      if (type === "text/css") return pageUnits(file);
      if (type === "application/xhtml+xml" || type === "text/html")
        return pageUnitsInline(file);
      return file;
    });
  });
}
