import { describe, expect, it } from "vitest";
import { untilInForce } from "./styles-in-force.ts";

/** As much of a document as is asked: the sheets it is set with. */
function section(sheets: object[]) {
  return { styleSheets: sheets } as unknown as Document;
}
const style = (sheet: object | null) =>
  ({ sheet }) as unknown as HTMLStyleElement;

describe("untilInForce", () => {
  it("does not wait for a style that is in force", () => {
    const sheet = {};
    expect(untilInForce(section([sheet]), style(sheet))).toBeNull();
  });

  it("does not wait for a style without a sheet", () => {
    expect(untilInForce(section([]), style(null))).toBeNull();
  });

  it("waits for a style the document takes late", async () => {
    const sheets = [{}];
    const late = {};
    let done = false;
    const wait = untilInForce(section(sheets), style(late))!.then(
      () => (done = true),
    );
    await new Promise((resolve) => setTimeout(resolve, 40));
    expect(done).toBe(false);
    sheets.push(late);
    await wait;
  });

  it("gives up on one the document never takes", async () => {
    await untilInForce(section([]), style({}));
  });
});
