import { describe, expect, it } from "vitest";

import { fitPage, pageNumber, takeParts } from "./pdf";

describe("fitPage", () => {
  const a5 = { width: 420, height: 595 };

  it("fills the room one way and stays inside it the other", () => {
    const tall = fitPage(a5, { width: 1000, height: 1134 });
    expect(tall.height).toBe(1134);
    expect(tall.width).toBe(800);
    expect(fitPage(a5, { width: 400, height: 1134 })).toMatchObject({
      width: 400,
      height: 566,
    });
  });

  it("leaves the same whole number of pixels on both sides", () => {
    for (const width of [999, 1000, 1001, 1002])
      expect((width - fitPage(a5, { width, height: 1133 }).width) % 2).toBe(0);
  });

  it("takes a strip's page, which has no end one way", () => {
    expect(fitPage(a5, { width: 900, height: Infinity })).toMatchObject({
      width: 900,
      height: 1275,
    });
  });

  it("never asks for a canvas iOS would leave empty", () => {
    const { width, height } = fitPage(
      { width: 420, height: 5950 },
      { width: 5000, height: Infinity },
    );
    expect(width * height).toBeLessThan(4096 * 4096);
  });
});

describe("takeParts", () => {
  it("joins the last part asked for with its neighbours, and no others", () => {
    const parts: [number, number][] = [
      [0, 10],
      [30, 40],
      [10, 20],
      [50, 60],
      [20, 30],
    ];
    expect(takeParts(parts).sort((a, b) => a[0] - b[0])).toEqual([
      [0, 10],
      [10, 20],
      [20, 30],
      [30, 40],
    ]);
    expect(parts).toEqual([[50, 60]]);
    expect(takeParts(parts)).toEqual([[50, 60]]);
    expect(takeParts(parts)).toEqual([]);
  });
});

it("a picture's path names its page", () => {
  expect(pageNumber("OEBPS/book.pdf#page=12")).toBe(12);
});
