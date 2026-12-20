/**
 * Chapters in a Latin script, and their quotation marks.
 *
 * The same characters — ’ “ ” — are as wide as a letter in an English
 * sentence and as wide as a character in a Chinese one. The typefaces
 * served for reading are Chinese and draw them wide, which opens a gap in
 * every "Daisy’s". A chapter in a Latin script is therefore marked, and the
 * reader's theme leads its font list with a face that holds only these
 * marks (scripts/build-quote-fonts.py).
 *
 * The text decides, not the language the book gives: Chinese books that say
 * they are in English are common.
 */

/** On the root element of a chapter in a Latin script. */
export const LATIN_MARK = "data-beepub-latin";

/** Enough to tell by: a book is not read through for it. */
const SAMPLE = 20_000;

const CJK =
  /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}\p{Script=Bopomofo}]/gu;
const LETTER = /\p{L}/gu;

/** Whether the text is in a script with narrow quotation marks: some words
 *  of Chinese in an English chapter do not change that. */
export function isLatinText(text: string): boolean {
  const sample = text.slice(0, SAMPLE);
  const letters = sample.match(LETTER)?.length ?? 0;
  const cjk = sample.match(CJK)?.length ?? 0;
  return letters > 0 && cjk / letters < 0.1;
}

/** For a chapter's document, once it has loaded. */
export function markLatinText(doc: Document) {
  if (isLatinText(doc.body?.textContent ?? ""))
    doc.documentElement.setAttribute(LATIN_MARK, "");
}
