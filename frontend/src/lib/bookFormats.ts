/** What a server library takes, by file extension, in the order people
 *  are told of it. `backend/tests/test_upload_formats.py` holds the other
 *  places that name the formats against the backend's list. */
export const UPLOAD_FORMATS = [
  "epub",
  "mobi",
  "azw3",
  "txt",
  "cbz",
  "cbr",
  "cb7",
];

/** Whether a book of this format was converted at ingest: its file is
 *  the EPUB made from the upload, and the upload is kept beside it. */
export function isConvertedFormat(format: string): boolean {
  return format !== "epub" && UPLOAD_FORMATS.includes(format);
}
