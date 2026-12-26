import { describe, expect, it } from "vitest";
import { bookFile } from "./inert.ts";

describe("bookFile", () => {
  it.each([
    ["text/html", "html", "text/html"],
    ["TEXT/HTML", "html", "text/html"],
    [" text/html ; charset=utf-8", "html", "text/html"],
    ["application/xhtml+xml", "xml", "application/xhtml+xml"],
    ["image/svg+xml", "xml", "image/svg+xml"],
    ["text/xml", "xml", "text/xml"],
    ["application/foo+xml", "xml", "application/xml"],
    ["text/xsl", "xml", "application/xml"],
  ])("reads %j as a document", (type, kind, as) => {
    expect(bookFile(type)).toEqual({ kind, type: as });
  });

  it.each([
    "text/javascript",
    "application/javascript",
    "application/x-javascript",
    "application/ecmascript",
    "text/jscript",
  ])("knows %j for a script", (type) => {
    expect(bookFile(type)).toEqual({ kind: "script" });
  });

  it.each([
    "text/css",
    "image/jpeg",
    "image/jpg",
    "audio/mpeg",
    "font/woff2",
    "application/x-font-ttf",
    "application/font-woff",
    "application/vnd.ms-opentype",
  ])("hands %j on as it is", (type) => {
    expect(bookFile(type)).toEqual({ kind: "data", type });
  });

  it.each(["", "application/x-foo", "application/pdf", "multipart/mixed"])(
    "hands %j on as mere bytes",
    (type) => {
      expect(bookFile(type)).toEqual({
        kind: "data",
        type: "application/octet-stream",
      });
    },
  );
});
