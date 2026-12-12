import { describe, expect, it, vi } from "vitest";
import type { BookTag } from "#lib/types.ts";

vi.mock("#lib/paraglide/runtime.js", () => ({ getLocale: () => "zh-Hant" }));

const { shownTags, tagsToEdit } = await import("./tags.ts");

const tag = (slug: string, label: string, source = "external"): BookTag => ({
  id: slug,
  tag: slug,
  label,
  label_hans: label,
  category: "genre",
  source,
  confidence: 1,
});

describe("a book's tags are one list", () => {
  it("is the automatic tags until the owner writes their own", () => {
    const book = {
      tags: null,
      epub_tags: ["科幻小說"],
      book_tags: [tag("science fiction", "科幻"), tag("horror", "恐怖")],
    };
    expect(shownTags(book).map((t) => [t.text, t.filter])).toEqual([
      ["科幻", "science fiction"],
      ["恐怖", "horror"],
    ]);
    expect(tagsToEdit(book)).toEqual(["科幻", "恐怖"]);
  });

  it("is the owner's list from then on", () => {
    const book = {
      tags: ["科幻", "讀書會選書", "science fiction"],
      epub_tags: ["科幻小說"],
      book_tags: [tag("science fiction", "科幻", "manual")],
    };
    expect(shownTags(book)).toEqual([
      { text: "科幻", filter: "science fiction", category: "genre" },
      { text: "讀書會選書", filter: "讀書會選書", category: null },
    ]);
    expect(tagsToEdit(book)).toEqual(book.tags);
  });

  it("starts from the file's tags when nothing automatic was found", () => {
    const book = { tags: null, epub_tags: ["海洋"], book_tags: [] };
    expect(shownTags(book)).toEqual([]);
    expect(tagsToEdit(book)).toEqual(["海洋"]);
  });

  it("can be empty, when the owner took them all off", () => {
    const book = { tags: [], epub_tags: ["海洋"], book_tags: [] };
    expect(shownTags(book)).toEqual([]);
    expect(tagsToEdit(book)).toEqual([]);
  });
});
