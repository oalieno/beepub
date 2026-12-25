/**
 * The pages of a PDF as pictures, for the image pager: PageImageCache's
 * counterpart. A page is drawn by pdf.js at the size it is shown at, one
 * page at a time and the ones on screen first, and handed over as an
 * object URL like any other picture.
 *
 * pdf.js reads the file through the book loader, a part at a time, and is
 * itself loaded only here, when a PDF is opened.
 */
import type {
  PDFDocumentLoadingTask,
  PDFDocumentProxy,
  PDFPageProxy,
  RenderTask,
} from "pdfjs-dist/legacy/build/pdf.mjs";

import type { BookLoader } from "./loaders/types";
import type { PageImages } from "./page-images";

/** The file is asked for in multiples of this. (What pdf.js looks up may
 *  lie scattered, a few bytes here and there: larger pieces come to most of
 *  the file.) */
const CHUNK = 64 * 1024;
/** Requests made at once, and the size up to which parts are joined in one
 *  (see takeParts). */
const REQUESTS = 6;
const MAX_JOINED = 1024 * 1024;
/** Pictures kept. (More when more are in use, as on a strip of small
 *  pages.) */
const KEPT = 16;
/** iOS draws nothing on a canvas of more than 4096 × 4096, and says
 *  nothing. */
const MAX_PIXELS = 16_000_000;
/** A long book's fonts are let go of after this many pages. */
const PAGES_BETWEEN_CLEANUPS = 40;

export interface Size {
  width: number;
  height: number;
}

/** Why no page of the PDF can be shown, in the reader's terms: the browser
 *  is too old for pdf.js, or the file cannot be read. */
export class PdfError extends Error {
  constructor(
    readonly reason: "browser" | "file",
    cause?: unknown,
  ) {
    super(`PDF: ${reason}`, { cause });
    this.name = "PdfError";
  }
}

/** The page was given up before it was drawn: the reader went elsewhere. */
export class PageNotWanted extends Error {}

/** `page` in the largest size that fits `room`, in whole pixels, and an
 *  even number of them short of the room: centred in it, the picture then
 *  lies on whole pixels too, and is not blurred between two. */
export function fitPage(page: Size, room: Size): Size & { scale: number } {
  const scale = Math.min(
    room.width / page.width,
    room.height / page.height,
    Math.sqrt(MAX_PIXELS / (page.width * page.height)),
  );
  const whole = (size: number, room: number) =>
    Math.max(
      1,
      room === Infinity
        ? Math.round(size)
        : Math.round(room - 2 * Math.round((room - size) / 2)),
    );
  return {
    scale,
    width: whole(page.width * scale, room.width),
    height: whole(page.height * scale, room.height),
  };
}

/** The page a picture's path names, from 1 (pages.ts writes them). */
export function pageNumber(path: string): number {
  return Number(path.split("#page=")[1]);
}

async function loadPdfjs() {
  // (Safari has it from 18 on, which is what pdf.js asks for.)
  if (!("parse" in URL)) throw new PdfError("browser");
  try {
    return await import("pdfjs-dist/legacy/build/pdf.mjs");
  } catch (e) {
    throw e instanceof SyntaxError ? new PdfError("browser", e) : e;
  }
}

type Part = [begin: number, end: number];

/** Takes the part asked for last from `parts`, with those that lie right
 *  before and after it. pdf.js may ask for hundreds at once, one by one —
 *  a long book's page records — and then for what the page on screen
 *  needs, which should not wait for them. */
export function takeParts(parts: Part[]): Part[] {
  const last = parts.pop();
  if (!last) return [];
  const taken = [last];
  let [begin, end] = last;
  while (end - begin < MAX_JOINED) {
    const next = parts.findIndex((p) => p[0] === end || p[1] === begin);
    if (next < 0) break;
    const [part] = parts.splice(next, 1);
    taken.push(part);
    begin = Math.min(begin, part[0]);
    end = Math.max(end, part[1]);
  }
  return taken;
}

interface Job {
  promise: Promise<string>;
  resolve: (url: string) => void;
  reject: (error: unknown) => void;
}

export class PdfPageImages implements PageImages {
  #loader: BookLoader;
  #href: string;
  #roomFor: (path: string) => Size;
  #onchange: (path: string, url: string | null) => void;

  #opening: Promise<PDFDocumentProxy> | null = null;
  #task: PDFDocumentLoadingTask | null = null;
  #destroyed = false;

  /** The pictures there are, the last used at the end. */
  #pictures = new Map<string, { url: string; size: string }>();
  #jobs = new Map<string, Job>();
  /** The pages wanted, the most urgent first: those asked for since the
   *  last prefetch, then the ones that named. */
  #wanted: string[] = [];
  #asked = new Set<string>();
  /** The page being drawn. */
  #drawing: { path: string; size: string; stop: (e: Error) => void } | null =
    null;
  /** Pages kept open for their enlarged parts (see drawPart). */
  #open = new Set<PDFPageProxy>();
  #working = false;
  #drawn = 0;

  /**
   * @param href  The PDF's path in the book.
   * @param roomFor  The room a page is shown in, in device pixels.
   * @param onchange  A picture given out earlier was drawn anew (its new
   *   URL) or let go of (null): the old URL is no longer good.
   */
  constructor(
    loader: BookLoader,
    href: string,
    roomFor: (path: string) => Size,
    onchange: (path: string, url: string | null) => void,
  ) {
    this.#loader = loader;
    this.#href = href;
    this.#roomFor = roomFor;
    this.#onchange = onchange;
  }

  /** Opens the file, unless it is open. Rejects with a PdfError when the
   *  browser or the file is to blame, and otherwise as the loader does. */
  open(): Promise<PDFDocumentProxy> {
    if (this.#destroyed) return Promise.reject(new PageNotWanted());
    this.#opening ??= this.#load().catch((e) => {
      this.#opening = null;
      throw e;
    });
    return this.#opening;
  }

  async #load(): Promise<PDFDocumentProxy> {
    const pdfjs = await loadPdfjs();
    // (Put there by vite.config.ts.)
    const files = new URL(`/pdfjs/${pdfjs.version}/`, location.href).href;
    pdfjs.GlobalWorkerOptions.workerSrc = `${files}pdf.worker.js`;

    const start = await this.#loader.loadRange(this.#href, 0, CHUNK);
    const range = new pdfjs.PDFDataRangeTransport(start.size, start.bytes);
    const parts: Part[] = [];
    let requests = 0;
    const failed = Promise.withResolvers<never>();
    failed.promise.catch(() => {});
    const fetchParts = async () => {
      if (requests >= REQUESTS) return;
      requests++;
      while (parts.length && !task.destroyed) {
        const taken = takeParts(parts);
        const from = Math.min(...taken.map(([begin]) => begin));
        const to = Math.max(...taken.map(([, end]) => end));
        try {
          const { bytes } = await this.#loader.loadRange(this.#href, from, to);
          if (task.destroyed) break;
          for (const [begin, end] of taken)
            range.onDataRange(begin, bytes.slice(begin - from, end - from));
        } catch (e) {
          // pdf.js has no word for a part that does not come, and would
          // wait for ever: the document is dropped, and opened again when
          // it is next needed.
          failed.reject(e);
          this.#drop(task, e as Error);
        }
      }
      requests--;
    };
    range.requestDataRange = (begin, end) => {
      parts.push([begin, end]);
      // (Once pdf.js has said all it has to say for now.)
      setTimeout(fetchParts);
    };
    const task = pdfjs.getDocument({
      range,
      rangeChunkSize: CHUNK,
      disableAutoFetch: true,
      disableStream: true,
      cMapUrl: `${files}cmaps/`,
      standardFontDataUrl: `${files}standard_fonts/`,
      wasmUrl: `${files}wasm/`,
      iccUrl: `${files}iccs/`,
      verbosity: pdfjs.VerbosityLevel.ERRORS,
    });
    this.#task = task;
    try {
      const doc = await Promise.race([task.promise, failed.promise]);
      if (this.#destroyed) throw new PageNotWanted();
      return doc;
    } catch (e) {
      this.#drop(task);
      const { name } = e as Error;
      throw /^(InvalidPDF|Password|UnknownError)Exception$/.test(name)
        ? new PdfError("file", e)
        : e;
    }
  }

  #drop(task: PDFDocumentLoadingTask, error?: Error) {
    if (this.#task === task) {
      this.#task = null;
      this.#opening = null;
      this.#open.clear();
      if (error) this.#drawing?.stop(error);
    }
    if (!task.destroyed) void task.destroy().catch(() => {});
  }

  #sizeOf(path: string): string {
    const { width, height } = this.#roomFor(path);
    return `${width}x${height}`;
  }

  /** The page's picture at the size it is now shown at. Rejects with
   *  PageNotWanted when the page is given up (see prefetch). */
  get(path: string): Promise<string> {
    this.#asked.add(path);
    if (!this.#wanted.includes(path)) this.#wanted.unshift(path);
    const size = this.#sizeOf(path);
    const picture = this.#pictures.get(path);
    if (picture?.size === size) {
      this.#pictures.delete(path);
      this.#pictures.set(path, picture);
      return Promise.resolve(picture.url);
    }
    // (Being drawn at a size that is no longer right: drawn again.)
    if (this.#drawing?.path === path && this.#drawing.size !== size)
      this.#drawing.stop(new PageNotWanted());
    let job = this.#jobs.get(path);
    if (!job) {
      job = Promise.withResolvers<string>();
      job.promise.catch(() => {});
      this.#jobs.set(path, job);
      void this.#work();
    }
    return job.promise;
  }

  /** The pages likely to be shown next, the likeliest first. What is
   *  neither among them nor was asked for since the last call is no longer
   *  wanted, and is not drawn. */
  prefetch(paths: readonly (string | null)[]) {
    const next = paths.filter((path) => path !== null);
    this.#wanted = [...new Set([...this.#asked, ...next])];
    for (const path of next) void this.get(path).catch(() => {});
    this.#asked.clear();
    for (const [path, job] of this.#jobs) {
      if (this.#wanted.includes(path)) continue;
      this.#jobs.delete(path);
      job.reject(new PageNotWanted());
      if (this.#drawing?.path === path) this.#drawing.stop(new PageNotWanted());
    }
    for (const page of this.#open) page.cleanup();
    this.#open.clear();
  }

  /** Draws what is wanted, one page after another, until all is there. */
  async #work() {
    if (this.#working) return;
    this.#working = true;
    for (;;) {
      const path = this.#wanted.find((p) => this.#jobs.has(p));
      if (path === undefined || this.#destroyed) break;
      const size = this.#sizeOf(path);
      const stopped = Promise.withResolvers<never>();
      stopped.promise.catch(() => {});
      const drawing = { path, size, stop: stopped.reject };
      this.#drawing = drawing;
      try {
        const url = await this.#draw(path, stopped.promise);
        this.#keep(path, { url, size });
        this.#jobs.get(path)?.resolve(url);
        this.#jobs.delete(path);
      } catch (e) {
        // (A page stopped but still wanted stays in line.)
        if (!(e instanceof PageNotWanted)) {
          this.#jobs.get(path)?.reject(e);
          this.#jobs.delete(path);
        }
      } finally {
        this.#drawing = null;
      }
      if (++this.#drawn % PAGES_BETWEEN_CLEANUPS === 0) {
        const doc = await this.#opening?.catch(() => null);
        // (Refused while a part is being drawn; then the next time.)
        await doc?.cleanup().catch(() => {});
      }
    }
    this.#working = false;
  }

  async #draw(path: string, stopped: Promise<never>): Promise<string> {
    const doc = await Promise.race([this.open(), stopped]);
    const page = await Promise.race([doc.getPage(pageNumber(path)), stopped]);
    const full = page.getViewport({ scale: 1 });
    const { scale, width, height } = fitPage(full, this.#roomFor(path));
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    let render: RenderTask | null = null;
    try {
      render = page.render({ canvas, viewport: page.getViewport({ scale }) });
      await Promise.race([render.promise, stopped]);
      const blob = await new Promise<Blob | null>((resolve) =>
        canvas.toBlob(resolve, "image/jpeg", 0.92),
      );
      if (!blob) throw new Error(`Could not draw ${path}`);
      if (this.#destroyed) throw new PageNotWanted();
      return URL.createObjectURL(blob);
    } catch (e) {
      render?.cancel();
      render?.promise.catch(() => {});
      throw e;
    } finally {
      release(canvas);
      if (!this.#open.has(page)) page.cleanup();
    }
  }

  #keep(path: string, picture: { url: string; size: string }) {
    const old = this.#pictures.get(path);
    this.#pictures.delete(path);
    this.#pictures.set(path, picture);
    if (old) {
      this.#onchange(path, picture.url);
      URL.revokeObjectURL(old.url);
    }
    let extra = this.#pictures.size - KEPT;
    for (const [other, { url }] of this.#pictures) {
      if (extra-- <= 0) break;
      if (this.#wanted.includes(other)) continue;
      this.#pictures.delete(other);
      this.#onchange(other, null);
      URL.revokeObjectURL(url);
    }
  }

  /** A part of a page as large as asked for: `width` is the whole page's,
   *  the rest says where the part lies in it, all in device pixels. For
   *  what is on screen while the page is enlarged. The canvas is the
   *  caller's to release. */
  async drawPart(
    path: string,
    width: number,
    part: Size & { x: number; y: number },
    signal: AbortSignal,
  ): Promise<HTMLCanvasElement> {
    const doc = await this.open();
    const page = await doc.getPage(pageNumber(path));
    signal.throwIfAborted();
    // (Kept until the reader moves on: the next part comes sooner.)
    this.#open.add(page);
    const canvas = document.createElement("canvas");
    canvas.width = part.width;
    canvas.height = part.height;
    const render = page.render({
      canvas,
      viewport: page.getViewport({
        scale: width / page.getViewport({ scale: 1 }).width,
        offsetX: -part.x,
        offsetY: -part.y,
      }),
    });
    const stop = () => render.cancel();
    signal.addEventListener("abort", stop);
    try {
      await render.promise;
      signal.throwIfAborted();
      return canvas;
    } catch (e) {
      release(canvas);
      throw e;
    } finally {
      signal.removeEventListener("abort", stop);
    }
  }

  destroy() {
    this.#destroyed = true;
    this.#drawing?.stop(new PageNotWanted());
    for (const job of this.#jobs.values()) job.reject(new PageNotWanted());
    this.#jobs.clear();
    if (this.#task) this.#drop(this.#task);
    for (const { url } of this.#pictures.values()) URL.revokeObjectURL(url);
    this.#pictures.clear();
  }
}

/** iOS counts a canvas against the page's memory until it is collected,
 *  unless it is made empty. */
export function release(canvas: HTMLCanvasElement) {
  canvas.width = 0;
  canvas.height = 0;
}
