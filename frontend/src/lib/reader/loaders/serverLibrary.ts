/**
 * Server book loader: the BookLoader contract over the existing per-entry
 * streamer `GET /api/books/{id}/content/{path}`.
 */
import { refreshAccessToken } from "#lib/api/client.ts";

import type { BookLoader } from "./types";

/** How long a request may go without a byte before it is given up. */
const STALL_MS = 15_000;

export class LoaderHttpError extends Error {
  constructor(
    public readonly href: string,
    public readonly status: number,
  ) {
    super(`${status} loading ${href}`);
    this.name = "LoaderHttpError";
  }
}

/**
 * @param root  Resource root ending in `/content/` (BookPayload.url).
 * @param authHeader  Fresh auth headers per request (native Bearer); null
 *   on web, where the HttpOnly cookie rides along same-origin.
 */
export function makeServerLoader(
  root: string,
  authHeader: (() => Record<string, string>) | null,
): BookLoader {
  const base = root.endsWith("/") ? root : root + "/";
  // Manifest hrefs arrive decoded (the parser decodeURI()s them); encode
  // per segment so spaces and CJK file names survive and `/` stays a
  // path separator for the `{path:path}` route.
  const urlFor = (href: string) =>
    base + href.split("/").map(encodeURIComponent).join("/");

  /** One request, given up when it stalls: the headers, and then every
   *  chunk of the body, have STALL_MS to arrive. A slow link that keeps
   *  delivering is never cut off; one that has gone silent (a phone that
   *  left its network without the socket noticing) rejects instead of
   *  holding the chapter behind it for good. */
  async function request(
    href: string,
    range?: string,
    // (A browser's cache takes requests for one address in turn, and could
    // put parts of two versions of a file together.)
    cache: RequestCache = range ? "no-store" : "default",
  ): Promise<{ chunks: Uint8Array[]; range: string | null } | null> {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    const alive = () => {
      clearTimeout(timer);
      timer = setTimeout(() => controller.abort(), STALL_MS);
    };
    alive();
    try {
      const ask = () =>
        fetch(urlFor(href), {
          headers: { ...authHeader?.(), ...(range ? { Range: range } : {}) },
          signal: controller.signal,
          cache,
        });
      let res = await ask();
      // (The login's short-lived half ran out while the book was open.)
      if (res.status === 401 && (await refreshAccessToken())) res = await ask();
      if (res.status === 404) return null;
      if (!res.ok) throw new LoaderHttpError(href, res.status);
      alive();
      const reader = res.body?.getReader?.();
      // (A fetch whose body is not a stream: the one deadline covers it.)
      const sent = res.status === 206 ? res.headers.get("Content-Range") : null;
      if (res.status === 206 && !sent)
        throw new Error(`A part of ${href} without its place in the whole`);
      if (!reader)
        return {
          chunks: [new Uint8Array(await res.arrayBuffer())],
          range: sent,
        };
      const chunks: Uint8Array[] = [];
      for (;;) {
        const { done, value } = await reader.read();
        if (done) return { chunks, range: sent };
        if (value) chunks.push(value);
        alive();
      }
    } finally {
      clearTimeout(timer);
    }
  }

  return {
    async loadText(href) {
      // The package says what is in the book, and is what a book that was
      // changed is known by: the browser asks whether the one it kept is
      // still good, and makes do with it when nobody answers.
      const res = href.endsWith(".opf")
        ? await request(href, undefined, "no-cache").catch((e) => {
            if (e instanceof LoaderHttpError) throw e;
            return request(href, undefined, "force-cache");
          })
        : await request(href);
      if (!res) return null;
      // As Response.text() reads it: UTF-8, a leading BOM dropped.
      const decoder = new TextDecoder();
      let text = "";
      for (const chunk of res.chunks)
        text += decoder.decode(chunk, { stream: true });
      return text + decoder.decode();
    },
    async loadBlob(href) {
      const res = await request(href);
      if (res) return new Blob(res.chunks as BlobPart[]);
      // A missing image or stylesheet must not take the whole section
      // down: the parser awaits every referenced resource while rewriting
      // a section, so a rejection here would fail the chapter.
      console.warn(`[reader] missing entry in book: ${href}`);
      return new Blob([]);
    },
    async loadRange(href, begin, end) {
      const res = await request(href, `bytes=${begin}-${end - 1}`);
      if (!res) throw new LoaderHttpError(href, 404);
      const bytes = new Uint8Array(
        await new Blob(res.chunks as BlobPart[]).arrayBuffer(),
      );
      const size = /\/(\d+)$/.exec(res.range ?? "")?.[1];
      return size
        ? { bytes, size: Number(size) }
        : { bytes: bytes.slice(begin), size: bytes.length };
    },
    getSize: () => 0,
  };
}
