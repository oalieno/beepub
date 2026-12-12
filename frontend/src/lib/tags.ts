import { getLocale } from "#lib/paraglide/runtime.js";
import type { BookOut, BookTag } from "#lib/types.ts";

const ACRONYMS = new Set(["ai", "bl", "cjk", "lgbtq", "rpg", "sf", "vr", "ya"]);

function titleCaseTag(tag: string): string {
  return tag
    .split(/([ -])/)
    .map((part) => {
      if (part === " " || part === "-") return part;
      const lower = part.toLowerCase();
      if (ACRONYMS.has(lower)) return lower.toUpperCase();
      return lower.charAt(0).toUpperCase() + lower.slice(1);
    })
    .join("");
}

/** The tag as the interface language shows it. `label` is the
 *  Traditional Chinese label, `labelHans` the Simplified one. */
export function localizedTagLabel(
  tag: string,
  label?: string | null,
  labelHans?: string | null,
): string {
  const locale = getLocale();
  if (locale === "zh-Hans") return labelHans || label || tag;
  if (locale === "zh-Hant") return label || tag;
  return titleCaseTag(tag);
}

/** A tag of the curated vocabulary, with its names. */
export type CuratedTag = Pick<
  BookTag,
  "tag" | "label" | "label_hans" | "category"
>;

export interface ShownTag {
  text: string;
  /** What the library is filtered by when it is clicked. */
  filter: string;
  /** Null for a tag outside the curated vocabulary. */
  category: BookTag["category"] | null;
}

/** A curated tag as the interface language shows it. */
export function tagName(tag: CuratedTag): string {
  return localizedTagLabel(tag.tag, tag.label, tag.label_hans);
}

/** A book's tags as one list: the owner's own once they have edited it —
 *  none, if they took them all off — else the automatic ones (backend
 *  services/own_tags.py). */
export function shownTags(
  book: Pick<BookOut, "tags" | "book_tags">,
): ShownTag[] {
  const curated = book.book_tags ?? [];
  if (!book.tags)
    return curated.map((t) => ({
      text: tagName(t),
      filter: t.tag,
      category: t.category,
    }));
  // Keyed by what is read: "科幻" and "science fiction" are one tag.
  const shown = new Map<string, ShownTag>();
  for (const text of book.tags) {
    const same = text.toLowerCase();
    const match = curated.find((t) =>
      [t.tag, t.label, t.label_hans].some((l) => l?.toLowerCase() === same),
    );
    const tag: ShownTag = match
      ? { text: tagName(match), filter: match.tag, category: match.category }
      : { text, filter: text, category: null };
    if (!shown.has(tag.text)) shown.set(tag.text, tag);
  }
  return [...shown.values()];
}

/** What an edit of the book's tags starts from: the tags it shows. One
 *  no automatic tag was found for starts from its file's. */
export function tagsToEdit(
  book: Pick<BookOut, "tags" | "epub_tags" | "book_tags">,
): string[] {
  if (book.tags) return book.tags;
  const automatic = book.book_tags ?? [];
  return automatic.length ? automatic.map(tagName) : (book.epub_tags ?? []);
}
