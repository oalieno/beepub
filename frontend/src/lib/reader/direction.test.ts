import { describe, expect, it } from "vitest";
import { sectionDirection } from "./direction.ts";

/** As much of a section as is asked; `style` is its body's, computed.
 *  In a `hidden` frame Firefox has none. */
function section(
  style: { writingMode: string; direction: string },
  {
    root = "",
    body = "",
    hidden = false,
  }: { root?: string; body?: string; hidden?: boolean } = {},
) {
  let asked = 0;
  const frame = { style: { display: hidden ? "none" : "" } };
  const doc = {
    documentElement: { dir: root },
    body: { dir: body },
    defaultView: {
      frameElement: frame,
      getComputedStyle: () => {
        asked++;
        return frame.style.display === "none"
          ? { writingMode: "", direction: "" }
          : style;
      },
    },
  } as unknown as Document;
  return { doc, frame, asked: () => asked };
}
const HORIZONTAL = { writingMode: "horizontal-tb", direction: "ltr" };
const VERTICAL = { writingMode: "vertical-rl", direction: "ltr" };

describe("sectionDirection", () => {
  it("takes the book's settled mode without looking at the page", () => {
    // (Not yet in the reader's styles, as WebKit may have it.)
    const late = section(HORIZONTAL, { root: "rtl" });
    expect(sectionDirection(late.doc, "vertical")).toEqual({
      vertical: true,
      rtl: false,
    });
    const own = section(VERTICAL);
    expect(sectionDirection(own.doc, "horizontal")).toEqual({
      vertical: false,
      rtl: false,
    });
    expect(late.asked() + own.asked()).toBe(0);
  });

  it("reads a section's own styles where nothing is settled", () => {
    expect(sectionDirection(section(HORIZONTAL).doc, null)).toEqual({
      vertical: false,
      rtl: false,
    });
    expect(sectionDirection(section(VERTICAL).doc, null)).toEqual({
      vertical: true,
      rtl: false,
    });
  });

  it("reads them in a frame that is not displayed", () => {
    const { doc, frame } = section(
      { writingMode: "vertical-rl", direction: "rtl" },
      { hidden: true },
    );
    expect(sectionDirection(doc, null)).toEqual({ vertical: true, rtl: true });
    expect(frame.style.display).toBe("none");
  });

  it("takes leftward columns from the CSS, the body or the root", () => {
    const rtl = { vertical: false, rtl: true };
    const css = section({ writingMode: "horizontal-tb", direction: "rtl" });
    expect(sectionDirection(css.doc, null)).toEqual(rtl);
    for (const dirs of [{ body: "rtl" }, { root: "rtl" }])
      expect(sectionDirection(section(HORIZONTAL, dirs).doc, null)).toEqual(
        rtl,
      );
  });
});
