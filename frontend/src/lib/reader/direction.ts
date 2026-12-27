/**
 * Which way a section runs: whether its lines are vertical, and whether
 * its columns go from right to left.
 *
 * The core asks this once for each document it renders and hands the
 * answer to everything that lays the document out — the paginator, the
 * scroll strip, the reader around them (ReaderCore.directionOf). Nobody
 * else reads it off the page: two who each look for themselves, one of
 * them a moment too early, lay out the two halves of one book.
 *
 * (The geometry of a piece of text inside a section — a mark, a
 * selection, an upright number — is another question, asked of that
 * text.)
 */

export interface SectionDirection {
  vertical: boolean;
  /** Its own columns run leftward (`dir`, or the CSS direction). */
  rtl: boolean;
}

/**
 * `forced`: the writing mode every section of the book is set in, by the
 * reader's choice or because the book's own was settled when it was
 * opened. The injected rules see to it, the CSS direction included, and
 * there is nothing to read. Null leaves it to the section's own styles,
 * which have to be in force by then (styles-in-force.ts).
 */
export function sectionDirection(
  doc: Document,
  forced: "horizontal" | "vertical" | null,
): SectionDirection {
  if (forced) return { vertical: forced === "vertical", rtl: false };
  const { writingMode, direction } = bodyStyle(doc);
  return {
    vertical: writingMode.startsWith("vertical"),
    rtl:
      doc.body.dir === "rtl" ||
      direction === "rtl" ||
      doc.documentElement.dir === "rtl",
  };
}

/** Firefox computes no style in a frame that is not displayed, as the
 *  paginator's is not until it is laid out: it is, for the asking. */
function bodyStyle(doc: Document) {
  const read = () => {
    const style = doc.defaultView?.getComputedStyle(doc.body);
    return {
      writingMode: style?.writingMode ?? "",
      direction: style?.direction ?? "",
    };
  };
  const style = read();
  const frame = doc.defaultView?.frameElement as HTMLElement | null | undefined;
  if (style.writingMode || !frame) return style;
  const { display } = frame.style;
  frame.style.display = "block";
  const shown = read();
  frame.style.display = display;
  return shown;
}
