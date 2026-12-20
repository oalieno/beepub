import { describe, expect, it } from "vitest";

import { isLatinText } from "./latin";

describe("the script a chapter is in", () => {
  it.each([
    "So we beat on, boats against the current.",
    "Élève, où êtes-vous ? — « Ici ! »",
    "He wrote 論語 on the board, and then explained what the title of the book means.",
    "Глава первая",
  ])("has narrow quotation marks: %s", (text) => {
    expect(isLatinText(text)).toBe(true);
  });

  it.each([
    "子曰：“學而時習之，不亦說乎？”",
    "他說：“我在 Daisy’s Dock 等你。”",
    "「はい」と彼は言った。",
    "그는 “네”라고 말했다.",
    "",
    "* * * 123",
  ])("has wide ones, or cannot be told: %s", (text) => {
    expect(isLatinText(text)).toBe(false);
  });

  it("is told from the beginning of a long chapter", () => {
    expect(isLatinText("word ".repeat(10_000) + "字".repeat(50_000))).toBe(
      true,
    );
  });
});
