/** The formats a server library takes, in the order people are told of
 *  them. `backend/tests/test_upload_formats.py` holds the other
 *  places that name the formats against the backend's list. */
export const UPLOAD_FORMATS = [
  "epub",
  "mobi",
  "azw3",
  "fb2",
  "txt",
  "cbz",
  "cbr",
  "cb7",
];

/** The endings of the files these come in. (FB2 mostly goes round zipped.) */
export const UPLOAD_EXTENSIONS = [
  ...UPLOAD_FORMATS.map((format) => `.${format}`),
  ".fbz",
  ".fb2.zip",
];

/** Whether a book of this format was converted at ingest: its file is
 *  the EPUB made from the upload, and the upload is kept beside it. */
export function isConvertedFormat(format: string): boolean {
  return format !== "epub" && UPLOAD_FORMATS.includes(format);
}
