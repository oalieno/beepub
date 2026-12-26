/**
 * Marks drawn over the picture of a page: highlights, underlines and the
 * selection, on an SVG in the page's own points. It fills the box the
 * picture has and fits in it the way the picture does, so the two lie on
 * each other at any size.
 */
import type { AnnotationStyle } from "./annotations";
import type { Piece } from "./page-text";
import { Overlayer } from "./vendor/foliate/overlayer.js";

export interface PageMark {
  key: string;
  style: {
    kind: Exclude<AnnotationStyle["kind"], "illustration"> | "selection";
    color: string;
    opacity?: number;
  };
  pieces: Piece[];
}

/** The two sheets a page's marks are drawn on. The fills tint what is
 *  beneath them, the print staying as dark as it is; the lines and the
 *  selection lie on top. */
export type MarkSheet = "tint" | "ink";

/** Which side of its box a picture narrower than it lies against. */
export type Side = "left" | "center" | "right";

/** Of a line's height. */
const LINE_WIDTH = 0.09;

export const sheetOf = (mark: PageMark): MarkSheet =>
  mark.style.kind === "highlight" ? "tint" : "ink";

function paint({ style, pieces }: PageMark): SVGElement[] {
  const { kind, color } = style;
  if (kind === "highlight" || kind === "selection") {
    const g = Overlayer.highlight(
      pieces.map((p) => ({ left: p.x, top: p.y, ...p })),
      { color },
    ) as SVGElement;
    // (As the text reader has it: annotations.ts.)
    g.style.opacity = String(style.opacity ?? 0.5);
    g.style.mixBlendMode = "normal";
    return [g];
  }
  return pieces.map(({ x, y, width, height, vertical }) =>
    Overlayer[kind](
      [
        {
          left: x,
          top: y,
          right: x + width,
          bottom: y + height,
          width,
          height,
        },
      ],
      {
        color,
        width: (vertical ? width : height) * LINE_WIDTH,
        writingMode: vertical ? "vertical-rl" : "horizontal-tb",
      },
    ),
  );
}

/** One sheet of a page's marks, or null when there are none on it. */
export function drawMarks(
  marks: readonly PageMark[],
  sheet: MarkSheet,
  page: { width: number | null; height: number | null },
  side: Side = "center",
): SVGSVGElement | null {
  const wanted = marks.filter((mark) => sheetOf(mark) === sheet);
  if (!wanted.length) return null;
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", `0 0 ${page.width} ${page.height}`);
  const x = { left: "xMin", center: "xMid", right: "xMax" }[side];
  svg.setAttribute("preserveAspectRatio", `${x}YMid meet`);
  Object.assign(svg.style, {
    position: "absolute",
    inset: "0",
    width: "100%",
    height: "100%",
    pointerEvents: "none",
    mixBlendMode: sheet === "tint" ? "multiply" : "normal",
  });
  svg.dataset.marks = sheet;
  for (const mark of wanted) {
    const g = document.createElementNS("http://www.w3.org/2000/svg", "g");
    g.dataset.mark = mark.key;
    g.dataset.kind = mark.style.kind;
    g.append(...paint(mark));
    svg.append(g);
  }
  return svg;
}
