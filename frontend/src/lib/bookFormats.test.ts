import { describe, expect, it } from "vitest";

import {
  isConvertedFormat,
  UPLOAD_EXTENSIONS,
  UPLOAD_FORMATS,
} from "./bookFormats";

describe("UPLOAD_EXTENSIONS", () => {
  it("has a zipped FB2 under both its names", () => {
    expect(UPLOAD_EXTENSIONS).toEqual(
      expect.arrayContaining([".epub", ".fb2", ".fbz", ".fb2.zip"]),
    );
    expect(UPLOAD_EXTENSIONS).not.toContain(".zip");
  });
});

describe("isConvertedFormat", () => {
  it("is every upload format but EPUB and PDF", () => {
    expect(UPLOAD_FORMATS.filter((f) => !isConvertedFormat(f))).toEqual([
      "epub",
      "pdf",
    ]);
  });

  it("is not a paper book, nor a format the server does not take", () => {
    expect(isConvertedFormat("physical")).toBe(false);
    expect(isConvertedFormat("docx")).toBe(false);
    expect(isConvertedFormat("")).toBe(false);
  });
});
