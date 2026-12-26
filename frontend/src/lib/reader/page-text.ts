/**
 * Where the words of a PDF's page are. The page itself is a picture; the
 * server gives its text as a document beside it, a `<p>` for every
 * paragraph, whose `data-at` says where on the page each of its lines
 * lies and how much of the line each character takes.
 *
 * That document is never rendered. A piece of text is a DOM Range on it,
 * as in any other book, so CFIs, anchors and quotes work the same; what a
 * rendered page would be asked (which character is here, where is this
 * range) is asked here, in the page's own points, from its top left.
 */
import type { Point } from "./curl";
import { snapRangeToWordBounds } from "./word-snap";

export interface Box {
  x: number;
  y: number;
  width: number;
  height: number;
}

/** What a range covers of one line. */
export interface Piece extends Box {
  /** The line runs up or down the page. */
  vertical: boolean;
}

/** What leads somewhere when touched: to a page of the book, or out of it. */
export interface Link {
  boxes: Box[];
  /** Its address on the web; null when it leads to a page. */
  url: string | null;
  /** The page's index, and the point on it that is meant, if one is. */
  page: number;
  to: Point | null;
}

/** A place between two characters of a paragraph, as a Range has it. */
export interface TextPlace {
  node: Text;
  offset: number;
}

/** The way a line runs: right, left, down (vertical text) or up. */
type Way = "r" | "l" | "d" | "u";

/** Mostly a whole line; where the PDF sets one in parts, a part of it. */
interface Line {
  node: Text;
  /** Its first character's offset in the paragraph. */
  start: number;
  /** How far along the line each of its characters reaches. */
  ends: number[];
  box: Box;
  way: Way;
}

/** Lines of one paragraph that lie together: all of it, or what of it is
 *  in one column. */
interface Block {
  /** Line by line, each in the parts it was given in. */
  rows: Line[][];
  vertical: boolean;
  /** Its extent along its lines and across them. */
  along: Interval;
  across: Interval;
  /** `along`, with the empty paper beside its lines that belongs to it. */
  reach: Interval;
}

type Interval = [from: number, to: number];

/** Tenths of a point, as the server writes them. */
const UNIT = 10;
/** The space between two lines still counts as text. */
const LEADING = 0.35;
/** A place beside a block is further from it than one above or below. */
const BESIDE = 2;
/** How far below the point a link leads to its line may be. */
const LINK_REACH = 40;

const isVertical = (line: Line) => line.way === "d" || line.way === "u";

/** What a paragraph's `data-at` says. A line that cannot be read is left
 *  out: its text is there, but cannot be pointed at. */
export function readLines(node: Text, at: string): Line[] {
  const length = node.data.length;
  const entries = at
    .split(";")
    .map((entry) => entry.trim().split(/\s+/))
    .filter((parts) => parts.length > 6 && /^[rldu]$/.test(parts[5]));
  return entries.flatMap((parts, i) => {
    const way = parts[5] as Way;
    const [start, x, y, width, height] = parts.slice(0, 5).map(Number);
    const count = Math.min(Number(entries[i + 1]?.[0] ?? length), length);
    let end = 0;
    const ends = parts
      .slice(6, 6 + count - start)
      .map((advance) => (end += Number(advance)) / UNIT);
    if (![start, x, y, width, height, end].every(Number.isFinite)) return [];
    if (!ends.length) return [];
    const box = {
      x: x / UNIT,
      y: y / UNIT,
      width: width / UNIT,
      height: height / UNIT,
    };
    return [{ node, start, ends, box, way }];
  });
}

function readLink(a: Element): Link[] {
  const numbers = (text: string | null) =>
    (text ?? "")
      .trim()
      .split(/\s+/)
      .map((n) => Number(n) / UNIT);
  const boxes = (a.getAttribute("data-at") ?? "")
    .split(";")
    .map(numbers)
    .filter((box) => box.length === 4 && box.every(Number.isFinite))
    .map(([x, y, width, height]) => ({ x, y, width, height }));
  const href = a.getAttribute("href") ?? "";
  const url = /^(https?|mailto):/i.test(href) ? href : null;
  const page = Number(/^page-(\d+)\.xhtml$/.exec(href)?.[1]) - 1;
  if (!boxes.length || (!url && !(page >= 0))) return [];
  const [x, y] = numbers(a.getAttribute("data-to"));
  return [{ boxes, url, page, to: Number.isFinite(y) ? { x, y } : null }];
}

/** How far along a line a point is. */
function alongLine({ way, box }: Line, { x, y }: Point): number {
  if (way === "r") return x - box.x;
  if (way === "l") return box.x + box.width - x;
  if (way === "d") return y - box.y;
  return box.y + box.height - y;
}

const horizontalOf = (box: Box): Interval => [box.x, box.x + box.width];
const verticalOf = (box: Box): Interval => [box.y, box.y + box.height];
const hull = (intervals: Interval[]): Interval => [
  Math.min(...intervals.map(([from]) => from)),
  Math.max(...intervals.map(([, to]) => to)),
];
const overlap = (a: Interval, b: Interval) => a[0] < b[1] && b[0] < a[1];
const middle = ([from, to]: Interval) => (from + to) / 2;
const distance = ([from, to]: Interval, at: number) =>
  Math.max(from - at, at - to, 0);

/** A line's extent along itself and across. */
const alongOf = (line: Line) =>
  isVertical(line) ? verticalOf(line.box) : horizontalOf(line.box);
const acrossOf = (line: Line) =>
  isVertical(line) ? horizontalOf(line.box) : verticalOf(line.box);

/** Whether two boxes lie one after the other on one line of the page: at
 *  the same height, and nearer to each other than two columns are. */
function sameLine(a: Box, b: Box, vertical: boolean): boolean {
  const [alongA, acrossA] = vertical
    ? [verticalOf(a), horizontalOf(a)]
    : [horizontalOf(a), verticalOf(a)];
  const [alongB, acrossB] = vertical
    ? [verticalOf(b), horizontalOf(b)]
    : [horizontalOf(b), verticalOf(b)];
  return (
    distance(acrossA, middle(acrossB)) === 0 &&
    distance(acrossB, middle(acrossA)) === 0 &&
    Math.max(alongB[0] - alongA[1], alongA[0] - alongB[1]) <
      acrossB[1] - acrossB[0]
  );
}

function blocksOf(lines: Line[]): Block[] {
  const blocks: Block[] = [];
  let before: Line | null = null;
  for (const line of lines) {
    const vertical = isVertical(line);
    const along = alongOf(line);
    const across = acrossOf(line);
    const last = blocks.at(-1);
    let row: Line[] | null = null;
    if (last && before?.node === line.node && last.vertical === vertical) {
      if (sameLine(before.box, line.box, vertical)) {
        row = last.rows.at(-1)!;
      } else if (
        overlap(last.along, along) &&
        // (Back up the page: the next column.)
        (vertical || across[0] > before.box.y)
      ) {
        last.rows.push((row = []));
      }
    }
    if (last && row) {
      row.push(line);
      last.along = hull([last.along, along]);
      last.across = hull([last.across, across]);
    } else {
      blocks.push({ rows: [[line]], vertical, along, across, reach: along });
    }
    before = line;
  }
  // The paper after a short line belongs to it, up to where the text
  // above and below ends — but not across into the next column.
  for (const block of blocks) {
    const others = blocks.filter((b) => b.vertical === block.vertical);
    const reach = hull(
      [...others.filter((b) => overlap(b.along, block.along)), block].map(
        (b) => b.along,
      ),
    );
    for (const other of others) {
      if (overlap(other.along, block.along)) continue;
      if (other.rows.length < 2 && !overlap(other.across, block.across))
        continue;
      if (other.along[0] >= block.along[1])
        reach[1] = Math.min(reach[1], (other.along[0] + block.along[1]) / 2);
      else reach[0] = Math.max(reach[0], (other.along[1] + block.along[0]) / 2);
    }
    block.reach = reach;
  }
  return blocks;
}

export class PageText {
  readonly doc: Document;
  #lines: Line[];
  #blocks: Block[] | null = null;
  #links: Link[];

  constructor(doc: Document) {
    this.doc = doc;
    this.#lines = Array.from(doc.getElementsByTagName("p")).flatMap((p) => {
      const at = p.getAttribute("data-at");
      const text = p.firstChild;
      return at && text?.nodeType === 3 ? readLines(text as Text, at) : [];
    });
    this.#links = Array.from(doc.getElementsByTagName("a")).flatMap(readLink);
  }

  /** The link at a point, or the nearest within `slack` of it. */
  linkAt(point: Point, slack = 0): Link | null {
    let found: Link | null = null;
    let nearest = Infinity;
    for (const link of this.#links)
      for (const box of link.boxes) {
        const far = Math.hypot(
          distance(horizontalOf(box), point.x),
          distance(verticalOf(box), point.y),
        );
        if (far <= slack && far < nearest) [found, nearest] = [link, far];
      }
    return found;
  }

  /** The line a link means that leads to a point: the first that begins
   *  there or a little below, in the column the point is in. */
  lineFrom({ x, y }: Point): Range | null {
    let found: Line | null = null;
    let nearest = Infinity;
    for (const line of this.#lines) {
      const { box } = line;
      const below = box.y + box.height / 2 - y;
      if (below < 0 || below > LINK_REACH) continue;
      const far = below + distance(horizontalOf(box), x);
      if (far < nearest) [found, nearest] = [line, far];
    }
    if (!found) return null;
    const { node, start, ends } = found;
    return this.range(
      { node, offset: start },
      { node, offset: Math.min(start + ends.length, node.data.length) },
    );
  }

  /** The character at a point, unless there is none there or within
   *  `slack` of it. */
  #characterAt(point: Point, slack: number): TextPlace | null {
    let found: Line | null = null;
    let nearest = Infinity;
    for (const line of this.#lines) {
      const { box } = line;
      const dx = distance(horizontalOf(box), point.x);
      const dy = distance(verticalOf(box), point.y);
      const [beside, off, thickness] = isVertical(line)
        ? [dy, dx, box.width]
        : [dx, dy, box.height];
      if (beside > slack || off > slack + thickness * LEADING) continue;
      // (By the middles of the lines: their boxes may overlap.)
      const far = Math.hypot(
        beside,
        middle(acrossOf(line)) - (isVertical(line) ? point.x : point.y),
      );
      if (far < nearest) [found, nearest] = [line, far];
    }
    if (!found) return null;
    const { node, start, ends } = found;
    // (A character without a width is nowhere: the one that takes the
    // place is found.)
    const along = Math.min(alongLine(found, point), ends.at(-1)! - 0.001);
    const i = ends.findIndex((end) => end > along);
    if (i < 0) return null;
    // (Both halves of a character in two units are that character.)
    const low = /[\udc00-\udfff]/.test(node.data[start + i]);
    return { node, offset: start + i - (low ? 1 : 0) };
  }

  /** Whether a point is on the text, or as near to it as `slack`. */
  isText(point: Point, slack = 0): boolean {
    return !!this.#characterAt(point, slack);
  }

  /** The word at a point (a single character of a script written without
   *  spaces), or null where there is none. */
  wordAt(point: Point, slack = 0): Range | null {
    const at = this.#characterAt(point, slack);
    if (!at) return null;
    const character = String.fromCodePoint(
      at.node.data.codePointAt(at.offset)!,
    );
    if (!character.trim()) return null;
    return snapRangeToWordBounds(
      this.range(at, { node: at.node, offset: at.offset + character.length }),
    );
  }

  /** The place in the text nearest to a point, wherever on the page that
   *  is: where a selection drawn out to it ends. In columns it stays in
   *  the one the point is in. Null on a page without text. */
  placeNear(point: Point): TextPlace | null {
    this.#blocks ??= blocksOf(this.#lines);
    const nearest = <T>(items: T[], far: (item: T) => number) => {
      let best: T | null = null;
      let least = Infinity;
      for (const item of items) {
        const d = far(item);
        if (d < least) [best, least] = [item, d];
      }
      return best;
    };
    // (Every block has its own notion of along and across.)
    const seen = (vertical: boolean) =>
      vertical ? [point.y, point.x] : [point.x, point.y];
    const block = nearest(this.#blocks, ({ vertical, reach, across }) => {
      const [along, off] = seen(vertical);
      return Math.hypot(BESIDE * distance(reach, along), distance(across, off));
    });
    if (!block) return null;
    const [at, off] = seen(block.vertical);
    const row = nearest(block.rows, (lines) =>
      Math.abs(middle(hull(lines.map(acrossOf))) - off),
    )!;
    const line = nearest(row, (part) => distance(alongOf(part), at))!;
    const { node, start, ends } = line;
    const along = alongLine(line, point);
    let offset = start;
    for (let i = 0; i < ends.length; i++) {
      const from = i ? ends[i - 1] : 0;
      if (ends[i] === from) continue;
      if (along < (from + ends[i]) / 2) break;
      offset = start + i + 1;
    }
    // (With what belongs to the character before it.)
    while (/[\p{M}\udc00-\udfff]/u.test(node.data[offset] ?? "")) offset++;
    return { node, offset };
  }

  /** The text between two places, whichever comes first. */
  range(a: TextPlace, b: TextPlace): Range {
    const range = this.doc.createRange();
    range.setStart(a.node, a.offset);
    range.collapse(true);
    if (range.comparePoint(b.node, b.offset) < 0)
      range.setStart(b.node, b.offset);
    else range.setEnd(b.node, b.offset);
    return range;
  }

  /** Where a range is on the page, a piece for every line it covers (one,
   *  also where the PDF sets the line in parts). */
  pieces(range: Range): Piece[] {
    const pieces: Piece[] = [];
    for (const line of this.#lines) {
      const { node, start, ends, box, way } = line;
      if (!range.intersectsNode(node)) continue;
      const first = node === range.startContainer ? range.startOffset : 0;
      const until =
        node === range.endContainer ? range.endOffset : node.data.length;
      // (The advances of the characters before and including the i-th.)
      const reached = (i: number) =>
        i <= 0 ? 0 : ends[Math.min(i, ends.length) - 1];
      const from = reached(first - start);
      const length = reached(until - start) - from;
      if (length <= 0) continue;
      const vertical = isVertical(line);
      const piece = {
        x:
          way === "r"
            ? box.x + from
            : way === "l"
              ? box.x + box.width - from - length
              : box.x,
        y:
          way === "d"
            ? box.y + from
            : way === "u"
              ? box.y + box.height - from - length
              : box.y,
        width: vertical ? box.width : length,
        height: vertical ? length : box.height,
        vertical,
      };
      const last = pieces.at(-1);
      if (last?.vertical === vertical && sameLine(last, piece, vertical))
        Object.assign(last, around([last, piece]));
      else pieces.push(piece);
    }
    return pieces;
  }
}

/** The box around some boxes. */
export function around(boxes: readonly Box[]): Box | null {
  if (!boxes.length) return null;
  const [left, right] = hull(boxes.map(horizontalOf));
  const [top, bottom] = hull(boxes.map(verticalOf));
  return { x: left, y: top, width: right - left, height: bottom - top };
}
