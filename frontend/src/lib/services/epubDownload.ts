/**
 * Download an EPUB over HTTP into the local library — the shared core
 * behind OPDS acquisition links and "download from the BeePub server".
 *
 * The file goes straight to a temp path via Filesystem.downloadFile
 * (native write, real progress events), is read back and handed to
 * importLocalBook as a File — the whole existing pipeline (digest dedup,
 * parse, cover extraction, chunked write, cleanup-on-failure) applies
 * unchanged. The body crosses the JS bridge once in each direction, same
 * as the picker import path.
 *
 * downloadFile is deprecated in favor of the @capacitor/file-transfer
 * plugin, but still ships in @capacitor/filesystem 8; staying on it avoids
 * a new native plugin. If Capacitor 9 drops it, file-transfer has the same
 * options/progress shape.
 *
 * Transport errors from the plugin propagate raw — callers wrap them in
 * their own error vocabulary. Import errors (DuplicateBookError,
 * InvalidEpubError) rethrow as-is; a non-2xx response may be persisted as
 * the file body by the plugin, which surfaces as InvalidEpubError.
 */
import { Directory, Filesystem } from "@capacitor/filesystem";

import {
  importLocalBook,
  type LocalBookEntry,
} from "#lib/services/localLibrary.ts";

export function sanitizeFilename(title: string): string {
  const cleaned = title
    .replace(/[/\\:*?"<>|]/g, " ")
    .replace(/[\u0000-\u001f]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  return cleaned || "book";
}

async function deleteTempQuiet(path: string): Promise<void> {
  try {
    await Filesystem.deleteFile({ path, directory: Directory.Cache });
  } catch {
    // Already gone
  }
}

/**
 * Download a book's file to a temp file and hand it straight to the OS share
 * sheet — "download to the phone": save to Files, AirDrop, open in
 * another reader app. No local-library involvement; the temp copy is
 * deleted once the sheet closes. Rejects when the user dismisses the
 * sheet — callers swallow cancellations.
 */
export async function downloadEpubToDevice(options: {
  url: string;
  headers: Record<string, string>;
  /** Names the shared file — receiving apps surface the filename. */
  title: string;
  extension: "epub" | "pdf";
  onProgress?: (pct: number | null) => void;
}): Promise<void> {
  const sharePath = `epub-share/${sanitizeFilename(options.title)}.${options.extension}`;
  const listener = await Filesystem.addListener("progress", (status) => {
    if (status.url !== options.url) return;
    options.onProgress?.(
      status.contentLength > 0
        ? Math.min(100, Math.round((status.bytes / status.contentLength) * 100))
        : null,
    );
  });
  try {
    await Filesystem.downloadFile({
      url: options.url,
      method: "GET",
      headers: options.headers,
      path: sharePath,
      directory: Directory.Cache,
      progress: true,
      recursive: true,
    });
    const { uri } = await Filesystem.getUri({
      path: sharePath,
      directory: Directory.Cache,
    });
    const { Share } = await import("@capacitor/share");
    await Share.share({ files: [uri] });
  } finally {
    void listener.remove();
    await deleteTempQuiet(sharePath);
  }
}

export async function downloadEpubToLibrary(options: {
  url: string;
  headers: Record<string, string>;
  /** Fallback title when the EPUB carries none (Content-Disposition isn't
   *  reliably surfaced by the plugin). */
  title: string;
  /** Progress metadata the source already knows (BeePub server books) —
   *  forwarded to the import so the entry carries authoritative values. */
  known?: {
    isImageBook?: boolean | null;
    sectionWeights?: number[] | null;
    title?: string | null;
  };
  onProgress?: (pct: number | null) => void;
}): Promise<LocalBookEntry> {
  const tempPath = `epub-dl/${crypto.randomUUID()}.epub`;

  // The download queue runs one book at a time and a book is never queued
  // and shared at once, so filtering by url is unambiguous. null pct = no
  // content-length, indeterminate.
  const listener = await Filesystem.addListener("progress", (status) => {
    if (status.url !== options.url) return;
    options.onProgress?.(
      status.contentLength > 0
        ? Math.min(100, Math.round((status.bytes / status.contentLength) * 100))
        : null,
    );
  });

  try {
    await Filesystem.downloadFile({
      url: options.url,
      method: "GET",
      headers: options.headers,
      path: tempPath,
      directory: Directory.Cache,
      progress: true,
      recursive: true,
    });

    const result = await Filesystem.readFile({
      path: tempPath,
      directory: Directory.Cache,
    });
    let bytes: Uint8Array<ArrayBuffer>;
    if (typeof result.data === "string") {
      const binary = atob(result.data);
      bytes = new Uint8Array(binary.length);
      for (let i = 0; i < binary.length; i++) {
        bytes[i] = binary.charCodeAt(i);
      }
    } else {
      bytes = new Uint8Array(await result.data.arrayBuffer());
    }

    const file = new File([bytes], `${sanitizeFilename(options.title)}.epub`, {
      type: "application/epub+zip",
    });
    return await importLocalBook(file, options.known);
  } finally {
    void listener.remove();
    await deleteTempQuiet(tempPath);
  }
}
