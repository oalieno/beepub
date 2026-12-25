/**
 * Device-local book library — EPUBs imported from the file picker, owned by
 * the device rather than any server.
 *
 * Local books have no server identity, so the manifest is unscoped and books
 * are keyed by client-generated UUIDs. Each entry carries the KOReader
 * partial-md5 digest — the cross-device file identity that later links a
 * local book to server records (sync) and kosync documents, and that makes
 * re-imports of the same file detectable.
 */
import { Filesystem, Directory } from "@capacitor/filesystem";
import { Preferences } from "@capacitor/preferences";
import { Capacitor } from "@capacitor/core";
import { getServerUrl } from "#lib/api/client.ts";
import { computePartialMd5 } from "#lib/services/partialMd5.ts";
import { uint8ToBase64 } from "#lib/services/base64.ts";
import { isImageBookShare, isPictureText } from "#lib/reader/picture.ts";

const MANIFEST_KEY = "local-library";
const LINKS_KEY_PREFIX = "local-links";

// Filesystem.appendFile concatenates base64 strings, so each chunk must be
// a multiple of 3 bytes — otherwise per-chunk padding corrupts the file.
const WRITE_CHUNK = 3 * 1024 * 1024;

export interface LocalBookEntry {
  id: string;
  title: string;
  authors: string[];
  language: string | null;
  identifier: string | null;
  digest: string;
  filePath: string;
  coverPath: string | null;
  fileSize: number;
  importedAt: string;
  /** Set for a PDF from a server: the file is the EPUB of its pages, with
   *  the PDF inside, whose digest this entry has. */
  format?: "pdf";
  /** Same semantics as the server flag (text below the image-book
   *  threshold). Absent on entries imported before the field existed. */
  isImageBook?: boolean;
  /** Per-spine-section text sizes for weight-interpolated progress.
   *  Server values when the download source knew them, client-counted
   *  otherwise. Absent on pre-upgrade entries → uniform fallback. */
  sectionWeights?: number[] | null;
}

/** The same file (by digest) is already in the library. */
export class DuplicateBookError extends Error {
  constructor(public readonly existing: LocalBookEntry) {
    super(`Book already imported: ${existing.title}`);
    this.name = "DuplicateBookError";
  }
}

/** The picked file could not be parsed as an EPUB. */
export class InvalidEpubError extends Error {
  constructor(cause: unknown) {
    super("Not a readable EPUB file", { cause });
    this.name = "InvalidEpubError";
  }
}

// Reading state for local books lives in sibling Preferences keys; the
// library owns the naming so deletion can clear them (see removeLocalBook).
export const localProgressKey = (bookId: string) => `local-progress:${bookId}`;
export const localHighlightsKey = (bookId: string) =>
  `local-highlights:${bookId}`;
export const localInteractionKey = (bookId: string) =>
  `local-interaction:${bookId}`;

async function getManifest(): Promise<LocalBookEntry[]> {
  const { value } = await Preferences.get({ key: MANIFEST_KEY });
  if (!value) return [];
  try {
    return JSON.parse(value) as LocalBookEntry[];
  } catch {
    return [];
  }
}

async function saveManifest(entries: LocalBookEntry[]): Promise<void> {
  await Preferences.set({ key: MANIFEST_KEY, value: JSON.stringify(entries) });
}

export async function listLocalBooks(): Promise<LocalBookEntry[]> {
  return getManifest();
}

/** Patch progress metadata onto an existing entry — the upgrade path for
 *  manifests written before isImageBook/sectionWeights existed. */
export async function updateLocalBookMeta(
  bookId: string,
  meta: { isImageBook?: boolean; sectionWeights?: number[] | null },
): Promise<void> {
  const manifest = await getManifest();
  const entry = manifest.find((e) => e.id === bookId);
  if (!entry) return;
  if (meta.isImageBook !== undefined) entry.isImageBook = meta.isImageBook;
  if (meta.sectionWeights !== undefined)
    entry.sectionWeights = meta.sectionWeights;
  await saveManifest(manifest);
}

export async function getLocalBook(
  bookId: string,
): Promise<LocalBookEntry | null> {
  const manifest = await getManifest();
  return manifest.find((e) => e.id === bookId) ?? null;
}

export async function getLocalStorageUsage(): Promise<number> {
  const manifest = await getManifest();
  return manifest.reduce((sum, e) => sum + e.fileSize, 0);
}

// --- Server links ---
//
// A link ties a local book to a matching server book (same file, by
// digest). Links are scoped per server URL — a server book id only means
// anything on its own server. The manifest itself stays server-free.

function linksKey(): string | null {
  const server = getServerUrl().replace(/\/+$/, "");
  return server ? `${LINKS_KEY_PREFIX}:${server}` : null;
}

/** Local-book-id → server-book-id map for the configured server. */
export async function getLocalBookLinks(): Promise<Record<string, string>> {
  const key = linksKey();
  if (!key) return {};
  const { value } = await Preferences.get({ key });
  if (!value) return {};
  try {
    return JSON.parse(value) as Record<string, string>;
  } catch {
    return {};
  }
}

export async function setLocalBookLink(
  localBookId: string,
  serverBookId: string,
): Promise<void> {
  const key = linksKey();
  if (!key) return;
  const links = await getLocalBookLinks();
  links[localBookId] = serverBookId;
  await Preferences.set({ key, value: JSON.stringify(links) });
}

export async function clearLocalBookLink(localBookId: string): Promise<void> {
  const key = linksKey();
  if (!key) return;
  const links = await getLocalBookLinks();
  if (!(localBookId in links)) return;
  delete links[localBookId];
  await Preferences.set({ key, value: JSON.stringify(links) });
}

/** Drop a deleted book's links across every server, not just the current
 *  one — the local id is gone for good. */
async function clearLinksEverywhere(localBookId: string): Promise<void> {
  try {
    const { keys } = await Preferences.keys();
    for (const key of keys) {
      if (!key.startsWith(`${LINKS_KEY_PREFIX}:`)) continue;
      const { value } = await Preferences.get({ key });
      if (!value) continue;
      let links: Record<string, string>;
      try {
        links = JSON.parse(value) as Record<string, string>;
      } catch {
        continue;
      }
      if (!(localBookId in links)) continue;
      delete links[localBookId];
      await Preferences.set({ key, value: JSON.stringify(links) });
    }
  } catch {
    // Best-effort cleanup; a stale link entry is harmless.
  }
}

interface ParsedEpub {
  title: string | null;
  authors: string[];
  language: string | null;
  identifier: string | null;
  cover: Blob | null;
  sectionWeights: number[];
  isImageBook: boolean;
}

/** What the import reads of the foliate parser's book (untyped JS). */
interface ManifestItem {
  href: string;
  id: string;
  mediaType?: string;
}
interface ParsedBook {
  sections: {
    id: string;
    linear?: string;
    createDocument(): Promise<Document>;
    resolveHref(href: string): string;
  }[];
  metadata?: Record<string, unknown>;
  resources: {
    manifest: ManifestItem[];
    getItemByHref(href: string): ManifestItem | undefined;
  };
  getCover(): Promise<Blob | null>;
  loadBlob(href: string): Promise<Blob>;
}

/** Open EPUB bytes with the reader's own parser (the foliate EPUB over
 *  the in-memory zip loader). A file that is no zip, or no EPUB inside,
 *  is an InvalidEpubError. */
async function openEpub(buf: ArrayBuffer): Promise<ParsedBook> {
  const [{ EPUB }, { makeLocalLoader }] = await Promise.all([
    import("#lib/reader/vendor/foliate/epub.js"),
    import("#lib/reader/loaders/local.ts"),
  ]);
  try {
    const loader = await makeLocalLoader(buf);
    // sha1 undefined = foliate's WebCrypto default (font deobfuscation keys)
    return (await new EPUB({
      ...loader,
      sha1: undefined,
    }).init()) as unknown as ParsedBook;
  } catch (err) {
    throw new InvalidEpubError(err);
  }
}

/** The PDF inside a device copy of a PDF book (what the server's /offline
 *  gives: the EPUB of its pages with the file itself put in), as a view
 *  into `buf`; null for any other file. */
export async function pdfInside(
  buf: ArrayBuffer,
): Promise<Uint8Array<ArrayBuffer> | null> {
  const [{ default: JSZip }, { storedBytes }] = await Promise.all([
    import("jszip"),
    import("#lib/reader/loaders/local.ts"),
  ]);
  try {
    const zip = await JSZip.loadAsync(buf);
    const pdf = zip.file("OEBPS/book.pdf");
    return pdf && zip.file("OEBPS/pages.json") ? await storedBytes(pdf) : null;
  } catch {
    return null; // No zip: no EPUB either, as its reader will say.
  }
}

/** A metadata value as one string: foliate gives a language map (one
 *  name per script) where the OPF has alternates, and a contributor
 *  object where it has more than a name; the first name is the main one. */
function nameOf(value: unknown): string | null {
  if (typeof value === "string") return value.trim() || null;
  if (value && typeof value === "object") {
    if ("name" in value) return nameOf((value as { name: unknown }).name);
    for (const v of Object.values(value)) {
      const name = nameOf(v);
      if (name) return name;
    }
  }
  return null;
}

/** A metadata field foliate leaves single when there is one, a list
 *  when there are more. */
function listOf(value: unknown): unknown[] {
  if (value == null) return [];
  return Array.isArray(value) ? value : [value];
}

/** The book's authors; failing any (every creator an illustrator, an
 *  editor…), whoever else made it. */
function authorsOf(metadata: Record<string, unknown>): string[] {
  const names = (key: string) =>
    listOf(metadata[key]).flatMap((x) => nameOf(x) ?? []);
  const authors = names("author");
  if (authors.length) return authors;
  for (const key of [
    "illustrator",
    "artist",
    "editor",
    "translator",
    "colorist",
    "narrator",
    "contributor",
  ]) {
    const others = names(key);
    if (others.length) return others;
  }
  return [];
}

/** Per-section text sizes counted from the open archive — the client-side
 *  twin of the server's chunk aggregation. Whitespace is stripped so the
 *  numbers track visible text, not markup indentation. Read on the way:
 *  whether the book is an image book, by the server's rule (see
 *  $lib/reader/picture). */
async function countSectionWeights(
  book: ParsedBook,
): Promise<{ weights: number[]; isImageBook: boolean }> {
  const weights = new Array<number>(book.sections.length).fill(0);
  let linear = 0;
  let pictures = 0;
  for (const [index, section] of book.sections.entries()) {
    if (section.linear === "no") continue;
    linear += 1;
    try {
      const doc = await section.createDocument();
      const text = doc.body?.textContent ?? "";
      weights[index] = text.replace(/\s+/g, "").length;
      if (isPictureText(text)) pictures += 1;
    } catch {
      // Unloadable section weighs nothing, and counts as text: a book
      // that is mostly broken pages stays with the text reader.
    }
  }
  return { weights, isImageBook: isImageBookShare(linear, pictures) };
}

const IMAGE_TYPES: Record<string, string> = {
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  png: "image/png",
  gif: "image/gif",
  webp: "image/webp",
  svg: "image/svg+xml",
};

/** An image entry as a Blob typed by its manifest media type (the cover
 *  file is named by it), else by its extension. Null when not an image. */
async function imageBlob(book: ParsedBook, href: string): Promise<Blob | null> {
  const type =
    book.resources.getItemByHref(href)?.mediaType ??
    IMAGE_TYPES[href.split(".").pop()?.toLowerCase() ?? ""];
  if (!type?.startsWith("image/")) return null;
  const blob = await book.loadBlob(href);
  return blob.size ? new Blob([blob], { type }) : null;
}

/**
 * The cover: the one the book declares (properties="cover-image", EPUB2
 * <meta name="cover">, a guide reference) when it is an image — a guide
 * cover is often an XHTML page. Otherwise mirror the backend extractor's
 * fallbacks: a manifest image named like a cover, else the first image
 * on the first spine page (cover pages are conventionally spine[0]).
 */
async function coverBlob(book: ParsedBook): Promise<Blob | null> {
  try {
    const declared = await book.getCover();
    if (declared?.type.startsWith("image/") && declared.size) return declared;
  } catch {
    // fall through to the fallbacks
  }
  try {
    for (const item of book.resources.manifest) {
      if (
        item.mediaType?.startsWith("image/") &&
        item.href &&
        /cover/i.test(`${item.id} ${item.href}`)
      ) {
        const blob = await imageBlob(book, item.href);
        if (blob) return blob;
      }
    }

    const section = book.sections[0];
    if (!section) return null;
    const doc = await section.createDocument();
    const img = doc.querySelector("img[src], image");
    // || not ?? — an empty attribute must fall through to the next form.
    const src =
      img?.getAttribute("src") ||
      img?.getAttribute("xlink:href") ||
      img?.getAttribute("href");
    if (!src) return null;
    // Resolved against the page, as the reader resolves it.
    return await imageBlob(book, section.resolveHref(src.split("#")[0]));
  } catch {
    return null;
  }
}

/** Parse metadata and cover from EPUB bytes, in memory, with the reader's
 *  foliate parser. */
async function parseEpub(buf: ArrayBuffer): Promise<ParsedEpub> {
  const book = await openEpub(buf);
  const metadata = book.metadata ?? {};
  const cover = await coverBlob(book);
  const { weights: sectionWeights, isImageBook } =
    await countSectionWeights(book);
  return {
    title: nameOf(metadata.title),
    authors: authorsOf(metadata),
    language: nameOf(listOf(metadata.language)[0]),
    identifier: nameOf(metadata.identifier),
    cover,
    sectionWeights,
    isImageBook,
  };
}

async function deleteFileQuiet(path: string): Promise<void> {
  try {
    await Filesystem.deleteFile({ path, directory: Directory.Data });
  } catch {
    // Already gone
  }
}

/** Write a file in pieces: a whole book as one base64 string is more than
 *  the bridge to the app takes. */
async function writeInChunks(
  file: Blob,
  path: string,
  directory: Directory,
): Promise<void> {
  await Filesystem.writeFile({ path, data: "", directory, recursive: true });
  for (let offset = 0; offset < file.size; offset += WRITE_CHUNK) {
    const chunk = await file.slice(offset, offset + WRITE_CHUNK).arrayBuffer();
    await Filesystem.appendFile({
      path,
      data: uint8ToBase64(new Uint8Array(chunk)),
      directory,
    });
  }
}

/**
 * Import a picked EPUB file into the local library.
 *
 * Throws DuplicateBookError when the same file (by digest) is already
 * imported and InvalidEpubError when it fails to parse; both are thrown
 * before the library is touched, and a failure mid-write cleans up after
 * itself, so the manifest never references a partial import.
 */
export async function importLocalBook(
  file: File,
  /** Authoritative values from the download source (the server computed
   *  them from the same bytes) — beats the client-side count when given. */
  known?: {
    isImageBook?: boolean | null;
    sectionWeights?: number[] | null;
    /** The book's name where it came from: the server's may have been
     *  corrected there, while the file still carries what it was made
     *  with (a converter's dump name, a bare file name). */
    title?: string | null;
  },
): Promise<LocalBookEntry> {
  // Digest first, so duplicates are rejected before any parsing or copying
  // happens. A PDF's is that of the PDF, which is what the server and
  // e-readers know the book by.
  const buf = await file.arrayBuffer();
  const pdf = await pdfInside(buf);
  const digest = await computePartialMd5(pdf ?? file);
  const manifest = await getManifest();
  const existing = manifest.find((e) => e.digest === digest);
  if (existing) throw new DuplicateBookError(existing);

  const parsed = await parseEpub(buf);

  const id = crypto.randomUUID();
  const filePath = `local-books/${id}.epub`;
  let coverPath: string | null = null;
  try {
    if (parsed.cover) {
      coverPath = `local-covers/${id}.${parsed.cover.type === "image/png" ? "png" : "jpg"}`;
      await Filesystem.writeFile({
        path: coverPath,
        data: uint8ToBase64(new Uint8Array(await parsed.cover.arrayBuffer())),
        directory: Directory.Data,
        recursive: true,
      });
    }

    await writeInChunks(file, filePath, Directory.Data);
  } catch (err) {
    await deleteFileQuiet(filePath);
    if (coverPath) await deleteFileQuiet(coverPath);
    throw err;
  }

  const entry: LocalBookEntry = {
    id,
    title:
      known?.title?.trim() ||
      (parsed.title ?? file.name.replace(/\.epub$/i, "")),
    authors: parsed.authors,
    language: parsed.language,
    identifier: parsed.identifier,
    digest,
    filePath,
    coverPath,
    fileSize: file.size,
    importedAt: new Date().toISOString(),
    ...(pdf ? { format: "pdf" as const } : {}),
    isImageBook: known?.isImageBook ?? parsed.isImageBook,
    sectionWeights:
      known?.sectionWeights && known.sectionWeights.length > 0
        ? known.sectionWeights
        : parsed.sectionWeights,
  };
  manifest.push(entry);
  await saveManifest(manifest);
  return entry;
}

/**
 * Delete a local book, its cover, and its reading state.
 *
 * Hard delete is correct while the library is device-only; once sync
 * exists, book deletion needs its own tombstone so it can propagate.
 */
export async function removeLocalBook(bookId: string): Promise<void> {
  const manifest = await getManifest();
  const entry = manifest.find((e) => e.id === bookId);
  if (entry) {
    await deleteFileQuiet(entry.filePath);
    if (entry.coverPath) await deleteFileQuiet(entry.coverPath);
  }
  await saveManifest(manifest.filter((e) => e.id !== bookId));
  await Preferences.remove({ key: localProgressKey(bookId) });
  await Preferences.remove({ key: localHighlightsKey(bookId) });
  await Preferences.remove({ key: localInteractionKey(bookId) });
  await clearLinksEverywhere(bookId);
}

/**
 * Read a local book's EPUB as ArrayBuffer for the reader.
 *
 * Unlike the download cache, a read failure does NOT drop the manifest
 * entry — the local file is the only copy, so the entry stays visible and
 * deletion is the user's call.
 */
export async function readLocalBookBytes(
  bookId: string,
): Promise<ArrayBuffer | null> {
  const entry = await getLocalBook(bookId);
  if (!entry) return null;
  try {
    const result = await Filesystem.readFile({
      path: entry.filePath,
      directory: Directory.Data,
    });
    if (typeof result.data === "string") {
      const binary = atob(result.data);
      const bytes = new Uint8Array(binary.length);
      for (let i = 0; i < binary.length; i++) {
        bytes[i] = binary.charCodeAt(i);
      }
      return bytes.buffer;
    }
    return await (result.data as Blob).arrayBuffer();
  } catch {
    return null;
  }
}

/**
 * Hand a local book's file to the OS share sheet (native only): save to
 * Files, AirDrop, or open in another reader app. Shares a temp copy named
 * after the title — the stored file is `{uuid}.epub` and receiving apps
 * surface the filename. The copy is byte-identical, so the kosync digest
 * survives the round trip and progress sync still matches. (Of a PDF book
 * it is the PDF that is shared, not the file it is kept in.)
 *
 * Rejects when the user dismisses the sheet — callers should swallow
 * cancellations.
 */
export async function shareLocalBookFile(bookId: string): Promise<void> {
  const entry = await getLocalBook(bookId);
  if (!entry) throw new Error("Book not found");
  const { Share } = await import("@capacitor/share");
  const safeTitle =
    (entry.title || "")
      .replace(/[\\/:*?"<>|\u0000-\u001f]/g, " ")
      .replace(/\s+/g, " ")
      .trim()
      .slice(0, 80) || "book";
  const sharePath = `share/${safeTitle}.${entry.format ?? "epub"}`;
  await Filesystem.mkdir({
    path: "share",
    directory: Directory.Cache,
    recursive: true,
  }).catch(() => {});
  if (entry.format === "pdf") {
    const bytes = await readLocalBookBytes(bookId);
    const pdf = bytes && (await pdfInside(bytes));
    if (!pdf) throw new Error("Book not found");
    await writeInChunks(new Blob([pdf]), sharePath, Directory.Cache);
  } else {
    await Filesystem.copy({
      from: entry.filePath,
      directory: Directory.Data,
      to: sharePath,
      toDirectory: Directory.Cache,
    });
  }
  try {
    const { uri } = await Filesystem.getUri({
      path: sharePath,
      directory: Directory.Cache,
    });
    await Share.share({ files: [uri] });
  } finally {
    await Filesystem.deleteFile({
      path: sharePath,
      directory: Directory.Cache,
    }).catch(() => {});
  }
}

/** Get a WebView-safe cover URI for an entry.
 *  Always re-derives from disk — stored URIs go stale across app restarts. */
export async function getLocalCoverSrc(
  entry: LocalBookEntry,
): Promise<string | null> {
  if (!entry.coverPath) return null;
  try {
    const uriResult = await Filesystem.getUri({
      path: entry.coverPath,
      directory: Directory.Data,
    });
    return Capacitor.convertFileSrc(uriResult.uri);
  } catch {
    return null;
  }
}

/** What the book page shows beyond the manifest entry. */
export interface LocalBookDetails {
  description: string | null;
  publisher: string | null;
  published: string | null;
}

/**
 * The OPF's descriptive metadata, read from the stored file on demand —
 * the manifest keeps only what the shelf needs, and reading it here works
 * for books imported before the page existed. Null when the file is
 * missing or unreadable (the page just shows less).
 */
export async function readLocalBookDetails(
  bookId: string,
): Promise<LocalBookDetails | null> {
  const bytes = await readLocalBookBytes(bookId);
  if (!bytes) return null;
  try {
    const meta = (await openEpub(bytes)).metadata ?? {};
    return {
      description: nameOf(meta.description),
      publisher: nameOf(listOf(meta.publisher)[0]),
      published: nameOf(meta.published),
    };
  } catch {
    return null;
  }
}
