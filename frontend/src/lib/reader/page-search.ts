/**
 * Search in a PDF's text, which the server gives in one file (text.json:
 * every page's paragraphs), so that a search asks for nothing more.
 */

/** Where in the text a hit is, and the text around it. */
export interface PageHit {
  page: number;
  paragraph: number;
  /** Offsets in the paragraph. */
  start: number;
  end: number;
  excerpt: string;
}

/** The page is given back to the browser after this long. */
const SLICE_MS = 12;
/** As in the search of any other book (vendor/foliate/search.js). */
const CONTEXT = 50;

const folds = new Map<string, string>();

/** A character as it is compared: without case, accent or the particular
 *  form it was set in (a ligature, a full-width letter, one of the CJK
 *  radicals PDFs put in the place of characters). The kana's voicing marks
 *  are no accents. */
function foldCharacter(character: string): string {
  let folded = folds.get(character);
  if (folded === undefined) {
    folded = character
      .normalize("NFKD")
      .replace(/[\u0300-\u036f\u00ad]/g, "")
      .normalize("NFC")
      .toLowerCase()
      .replace(/\s+/g, " ");
    folds.set(character, folded);
  }
  return folded;
}

/** A text as it is compared, white space run together. `starts`, when
 *  given, is filled with where in the text each unit of it comes from. */
export function fold(text: string, starts?: number[]): string {
  let out = "";
  let at = 0;
  for (const character of text) {
    const folded = foldCharacter(character);
    if (folded && !(folded === " " && out.endsWith(" "))) {
      out += folded;
      for (let i = 0; starts && i < folded.length; i++) starts.push(at);
    }
    at += character.length;
  }
  return out;
}

/** Every place `needle` (folded) is in a paragraph. */
function* hitsIn(text: string, needle: string): Generator<[number, number]> {
  if (!fold(text).includes(needle)) return;
  const starts: number[] = [];
  const folded = fold(text, starts);
  starts.push(text.length);
  let from = 0;
  for (;;) {
    const at = folded.indexOf(needle, from);
    if (at < 0) return;
    from = at + needle.length;
    let end = from;
    // (To the end of the character the hit ends in.)
    while (end < folded.length && starts[end] === starts[from - 1]) end++;
    yield [starts[at], starts[end]];
  }
}

function excerptOf(text: string, start: number, end: number): string {
  const before = text.slice(0, start).trimStart();
  const after = text.slice(end).trimEnd();
  return [
    before.length < CONTEXT ? "" : "…",
    before.slice(-CONTEXT),
    text.slice(start, end),
    after.slice(0, CONTEXT),
    after.length < CONTEXT ? "" : "…",
  ].join("");
}

/**
 * The hits in a book's pages, first to last. They are handed over as they
 * are found, a slice of the work at a time, with the browser free to do
 * its own in between.
 */
export async function* searchPages(
  pages: readonly (readonly string[])[],
  query: string,
): AsyncGenerator<PageHit[]> {
  const needle = fold(query).trim();
  if (!needle) return;
  let hits: PageHit[] = [];
  let until = performance.now() + SLICE_MS;
  for (const [page, paragraphs] of pages.entries()) {
    for (const [paragraph, text] of paragraphs.entries())
      for (const [start, end] of hitsIn(text, needle))
        hits.push({
          page,
          paragraph,
          start,
          end,
          excerpt: excerptOf(text, start, end),
        });
    if (performance.now() < until) continue;
    yield hits;
    hits = [];
    await new Promise((resolve) => setTimeout(resolve));
    until = performance.now() + SLICE_MS;
  }
  yield hits;
}
