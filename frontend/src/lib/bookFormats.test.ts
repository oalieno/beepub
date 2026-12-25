import { describe, expect, it } from "vitest";

import { isConvertedFormat, UPLOAD_FORMATS } from "./bookFormats";

describe("isConvertedFormat", () => {
  it("is every upload format but EPUB", () => {
    expect(UPLOAD_FORMATS.filter((f) => !isConvertedFormat(f))).toEqual([
      "epub",
    ]);
  });

  it("is not a paper book, nor a format the server does not take", () => {
    expect(isConvertedFormat("physical")).toBe(false);
    expect(isConvertedFormat("pdf")).toBe(false);
    expect(isConvertedFormat("")).toBe(false);
  });
});
