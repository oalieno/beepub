/**
 * Download an OPDS acquisition link into the local library — a thin
 * wrapper over the shared EPUB download core that supplies OPDS Basic
 * auth and maps transport failures into the OPDS error vocabulary.
 */
import type { LocalBookEntry } from "#lib/services/localLibrary.ts";
import { downloadEpubToLibrary } from "#lib/services/epubDownload.ts";
import {
  DuplicateBookError,
  InvalidEpubError,
} from "#lib/services/localLibrary.ts";

import { authHeaders, OpdsError, type OpdsCredentials } from "./client";
import type { OpdsBookEntry } from "./parse";

/**
 * Rethrows DuplicateBookError / InvalidEpubError from importLocalBook and
 * OpdsError for transport failures.
 */
export async function downloadAndImport(
  entry: OpdsBookEntry,
  creds: OpdsCredentials | undefined,
  onProgress?: (pct: number | null) => void,
): Promise<LocalBookEntry> {
  const epubUrl = entry.epubUrl;
  if (!epubUrl) throw new OpdsError("http", 404);
  try {
    return await downloadEpubToLibrary({
      url: epubUrl,
      headers: authHeaders(epubUrl, creds),
      title: entry.title,
      onProgress,
    });
  } catch (err) {
    if (err instanceof DuplicateBookError || err instanceof InvalidEpubError)
      throw err;
    throw new OpdsError("network", undefined, err);
  }
}
