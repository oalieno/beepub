import { expect, type APIRequestContext } from "@playwright/test";
import { LIBRARY_NAME } from "./helpers";

/**
 * Small PDFs written by hand, so that a spec knows every colour on every
 * page and no binary has to be kept.
 */

/** Text in Courier, every character of which is 0.6 of the size wide. */
export interface PdfText {
  text: string;
  /** Where its first character begins, on its baseline, from the top left
   *  of the page. */
  x: number;
  y: number;
  /** 15 when left out: 9 points a character. */
  size?: number;
  /** Runs down the page instead of across. */
  down?: boolean;
}

export interface PdfPage {
  /** Points; A5 when left out. */
  size?: [number, number];
  rotate?: number;
  crop?: [number, number, number, number];
  /** The page's drawing, in PDF's own operators. */
  draw?: string;
  text?: PdfText[];
  /** Links: a rectangle measured as the text is, and the page (and how far
   *  down it) or the address it leads to. */
  links?: {
    at: [x: number, y: number, width: number, height: number];
    to: { page: number; y: number } | string;
  }[];
  /** Bytes of noise drawn as a picture in a corner of the page: weight. */
  noise?: number;
}

export interface PdfHeading {
  title: string;
  page: number;
}

/** `/Producer` and the like are left out: the title is all a book needs. */
export function buildPdf(
  title: string,
  pages: PdfPage[],
  outline: PdfHeading[] = [],
): Buffer {
  const objects: Buffer[] = [];
  const add = (body: string | Buffer) => objects.push(Buffer.from(body));
  const stream = (dict: string, data: Buffer) =>
    Buffer.concat([
      Buffer.from(`<< ${dict} /Length ${data.length} >>\nstream\n`),
      data,
      Buffer.from("\nendstream"),
    ]);
  add(""); // the catalog, once the rest is numbered
  add("");
  const kids: number[] = [];
  const font = pages.some((page) => page.text)
    ? add("<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>")
    : 0;
  for (const page of pages) {
    const [width, height] = page.size ?? [420, 595];
    let resources = "";
    let draw = page.draw ?? "";
    if (page.text) {
      resources += `/Font << /F ${font} 0 R >>`;
      for (const { text, x, y, size = 15, down } of page.text)
        draw +=
          `\n0 0 0 rg BT /F ${size} Tf ${down ? "0 -1 1 0" : "1 0 0 1"} ` +
          `${x} ${height - y} Tm (${text.replace(/[\\()]/g, "\\$&")}) Tj ET`;
    }
    if (page.noise) {
      const side = Math.floor(Math.sqrt(page.noise / 3));
      const image = add(
        stream(
          `/Type /XObject /Subtype /Image /Width ${side} /Height ${side} /ColorSpace /DeviceRGB /BitsPerComponent 8`,
          noise(side * side * 3),
        ),
      );
      resources += `/XObject << /Noise ${image} 0 R >>`;
      draw += "\nq 40 0 0 40 0 0 cm /Noise Do Q";
    }
    const content = add(stream("", Buffer.from(draw)));
    // (The pages have no numbers yet: put in below.)
    const links = (page.links ?? []).map(({ at: [x, y, w, h], to }) =>
      add(
        `<< /Type /Annot /Subtype /Link /Border [0 0 0] ` +
          `/Rect [${x} ${height - y - h} ${x + w} ${height - y}] ` +
          (typeof to === "string"
            ? `/A << /S /URI /URI (${to}) >> >>`
            : `/Dest [@${to.page} 0 R /XYZ 0 ${(pages[to.page].size?.[1] ?? 595) - to.y} null] >>`),
      ),
    );
    kids.push(
      add(
        `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${width} ${height}]` +
          (page.crop ? ` /CropBox [${page.crop.join(" ")}]` : "") +
          (page.rotate ? ` /Rotate ${page.rotate}` : "") +
          (links.length
            ? ` /Annots [${links.map((n) => `${n} 0 R`).join(" ")}]`
            : "") +
          ` /Contents ${content} 0 R /Resources << ${resources} >> >>`,
      ),
    );
  }
  objects.forEach((body, i) => {
    if (body.includes("/Subtype /Link"))
      objects[i] = Buffer.from(
        String(body).replace(/@(\d+)/, (_, n) => String(kids[Number(n)])),
      );
  });
  objects[1] = Buffer.from(
    `<< /Type /Pages /Count ${kids.length} /Kids [${kids.map((k) => `${k} 0 R`).join(" ")}] >>`,
  );
  let catalog = "/Type /Catalog /Pages 2 0 R";
  if (outline.length) {
    const root = objects.length + 1;
    const last = root + outline.length;
    add(
      `<< /Type /Outlines /First ${root + 1} 0 R /Last ${last} 0 R /Count ${outline.length} >>`,
    );
    outline.forEach((heading, i) => {
      const at = root + 1 + i;
      add(
        `<< /Title (${heading.title}) /Parent ${root} 0 R /Dest [${kids[heading.page]} 0 R /Fit]` +
          (at > root + 1 ? ` /Prev ${at - 1} 0 R` : "") +
          (at < last ? ` /Next ${at + 1} 0 R` : "") +
          " >>",
      );
    });
    catalog += ` /Outlines ${root} 0 R`;
  }
  objects[0] = Buffer.from(`<< ${catalog} >>`);
  const info = add(`<< /Title (${title}) >>`);

  const parts = [Buffer.from("%PDF-1.7\n%\xe2\xe3\xcf\xd3\n", "latin1")];
  const offsets: number[] = [];
  let length = parts[0].length;
  objects.forEach((body, i) => {
    offsets.push(length);
    const part = Buffer.concat([
      Buffer.from(`${i + 1} 0 obj\n`),
      body,
      Buffer.from("\nendobj\n"),
    ]);
    parts.push(part);
    length += part.length;
  });
  parts.push(
    Buffer.from(
      `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n` +
        offsets
          .map((o) => `${String(o).padStart(10, "0")} 00000 n \n`)
          .join("") +
        `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R /Info ${info} 0 R >>\nstartxref\n${length}\n%%EOF\n`,
    ),
  );
  return Buffer.concat(parts);
}

/** The same bytes every time: a file's digest is what it is found by. */
function noise(length: number): Buffer {
  const out = Buffer.alloc(length);
  let state = 1;
  for (let i = 0; i < length; i++) {
    state = (state * 48271) % 2147483647;
    out[i] = state & 0xff;
  }
  return out;
}

/** Fills a rectangle with a colour given as 0–255. */
export function fill(
  [r, g, b]: readonly number[],
  x: number,
  y: number,
  width: number,
  height: number,
): string {
  return `${r / 255} ${g / 255} ${b / 255} rg ${x} ${y} ${width} ${height} re f`;
}

/** The book of that title in the e2e library, uploaded if it is not there
 *  yet (the library outlives a run). */
export async function seedPdf(
  request: APIRequestContext,
  title: string,
  build: () => Buffer,
): Promise<string> {
  const libraries: { id: string; name: string }[] = await (
    await request.get("/api/libraries")
  ).json();
  const library = libraries.find((l) => l.name === LIBRARY_NAME)!.id;
  const search = new URLSearchParams({ library, search: title });
  const { items } = await (await request.get(`/api/books?${search}`)).json();
  const existing = items.find(
    (b: { display_title: string }) => b.display_title === title,
  );
  if (existing) return existing.id;
  const uploaded = await request.post("/api/books", {
    multipart: {
      file: {
        name: `${title}.pdf`,
        mimeType: "application/pdf",
        buffer: build(),
      },
      library_id: library,
    },
  });
  expect(uploaded.ok(), await uploaded.text()).toBeTruthy();
  return (await uploaded.json()).id;
}
