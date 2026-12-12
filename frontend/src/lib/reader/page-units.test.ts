import { describe, expect, it } from "vitest";
import { pageUnits, pageUnitsInline } from "./page-units";

const w = (n: number) => `calc(var(--beepub-vw, 1vw) * ${n})`;
const h = (n: number) => `calc(var(--beepub-vh, 1vh) * ${n})`;

describe("pageUnits", () => {
  it("measures viewport lengths by the page", () => {
    expect(pageUnits("a{min-width:90vw;min-height: 95vh}")).toBe(
      `a{min-width:${w(90)};min-height: ${h(95)}}`,
    );
    expect(pageUnits("margin: .5vw -5VH 100dvh 1.5svw")).toBe(
      `margin: ${w(0.5)} ${h(-5)} ${h(100)} ${w(1.5)}`,
    );
    expect(pageUnits("width: calc(100% - 5vw)")).toBe(
      `width: calc(100% - ${w(5)})`,
    );
    expect(pageUnits("font-size:4vmin")).toBe(
      "font-size:calc(min(var(--beepub-vw, 1vw), var(--beepub-vh, 1vh)) * 4)",
    );
  });

  it("is not applied twice", () => {
    const once = pageUnits("a{width:90vw}");
    // What is left to find is the fallback, inside var(): never reached.
    expect(once.match(/calc/g)).toHaveLength(1);
  });

  it("leaves names, other units and encoded files alone", () => {
    for (const css of [
      ".mt-5vh{margin:0}",
      ".w90vw{width:9em}",
      "#x5vw{width:50%}",
      "src:url(data:font/woff2;base64,AA+3vwQ/9vh+7vH=)",
    ])
      expect(pageUnits(css)).toBe(css);
  });
});

describe("pageUnitsInline", () => {
  it("reads style elements and attributes, not the text", () => {
    expect(
      pageUnitsInline(
        `<style type="text/css">p{width:50vw}</style><p class="a" style="height:10vh">set at 10vh</p>`,
      ),
    ).toBe(
      `<style type="text/css">p{width:${w(50)}}</style><p class="a" style="height:${h(10)}">set at 10vh</p>`,
    );
  });
});
