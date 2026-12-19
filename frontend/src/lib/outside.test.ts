import { describe, expect, it } from "vitest";
import { isOutside, withoutOutsideUrls } from "./outside";

const WEB = "https://reader.example/books/1/read";
const APP = "capacitor://localhost/books/1/read";

describe("isOutside", () => {
  it("is true of another site, however it is written", () => {
    for (const url of [
      "https://far.example/x.png",
      "http://reader.example/x.png",
      "//far.example/x.png",
      "  HTTPS://far.example/x.png",
    ])
      expect(isOutside(url, WEB), url).toBe(true);
    expect(isOutside("https://far.example/x.png", APP)).toBe(true);
  });

  it("is false of the app's own files, the book's, and what is no address", () => {
    for (const url of [
      "/fonts/a.woff2",
      "images/a.png",
      "https://reader.example/a.png",
      "blob:https://reader.example/1",
      "data:image/png;base64,AA//BB",
      "#note",
      "",
      "https://",
    ])
      expect(isOutside(url, WEB), url).toBe(false);
    expect(isOutside("capacitor://localhost/a.woff2", APP)).toBe(false);
  });
});

describe("withoutOutsideUrls", () => {
  it("empties the addresses on other sites and leaves the rest", () => {
    expect(
      withoutOutsideUrls(
        `@import "https://far.example/a.css"; @import 'b.css';
p { background: url(https://far.example/c.png) red; src: url( '//far.example/d.woff' ), url("blob:https://reader.example/2") }`,
        WEB,
      ),
    ).toBe(
      `@import ""; @import 'b.css';
p { background: url("") red; src: url(""), url("blob:https://reader.example/2") }`,
    );
  });
});
