import { describe, expect, it } from "vitest";
import { fold, searchPages, type PageHit } from "./page-search";

async function search(pages: string[][], query: string) {
  const all: PageHit[] = [];
  for await (const hits of searchPages(pages, query)) all.push(...hits);
  return all.map(({ page, paragraph, start, end }) => [
    page,
    paragraph,
    pages[page][paragraph].slice(start, end),
  ]);
}

describe("fold", () => {
  it("drops case, accents and the form a character was set in", () => {
    expect(fold("Éclair ﬁnal ＡＢ \u2f00")).toBe("eclair final ab 一");
    expect(fold("cafe\u0301")).toBe("cafe");
  });

  it("keeps the voicing marks of kana, which are other letters", () => {
    expect(fold("が")).toBe("が");
    expect(fold("が")).not.toBe(fold("か"));
  });

  it("runs white space together", () => {
    expect(fold("a \n\u00a0 b")).toBe("a b");
  });
});

describe("searchPages", () => {
  const PAGES = [
    ["The Heron waits.", "A heron, and a HERON again"],
    [],
    ["退潮之後，潮水又回來。", "The ﬁnal Résumé"],
  ];

  it("finds every hit, page by page, and where it is", async () => {
    expect(await search(PAGES, "heron")).toEqual([
      [0, 0, "Heron"],
      [0, 1, "heron"],
      [0, 1, "HERON"],
    ]);
    expect(await search(PAGES, "潮")).toEqual([
      [2, 0, "潮"],
      [2, 0, "潮"],
    ]);
    expect(await search(PAGES, "FINAL resume")).toEqual([
      [2, 1, "ﬁnal Résumé"],
    ]);
  });

  it("takes a ligature whole when the hit ends in it", async () => {
    expect(await search([["oﬃce"]], "of")).toEqual([[0, 0, "oﬃ"]]);
  });

  it("finds nothing for nothing", async () => {
    expect(await search(PAGES, "  ")).toEqual([]);
    expect(await search(PAGES, "albatross")).toEqual([]);
  });

  it("gives the text around a hit", async () => {
    const text = `${"a".repeat(60)} heron ${"b".repeat(60)}`;
    const [[hit]] = await Array.fromAsync(searchPages([[text]], "heron"));
    expect(hit.excerpt).toBe(`…${"a".repeat(49)} heron ${"b".repeat(49)}…`);
  });
});
