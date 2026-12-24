/**
 * How long somebody has been reading: the time between one page turn and
 * the next, and from the book's opening to the first. A longer gap than
 * MAX_GAP_MS is somebody who walked away, and counts for nothing.
 *
 * Two keep it. Books read from a BeePub server hand the seconds to the
 * server with the next progress save (takeSeconds); what does not arrive is
 * put back and goes with the one after. Books the server does not see go
 * into the device's own ledger (readingLedger.ts).
 */
const MAX_GAP_MS = 300_000;
/** What the server takes in one save. */
const MAX_SECONDS = 86_400;

let last: number | null = null;
let unsentMs = 0;

/** A book is on screen: its first page starts to count. */
export function openReading() {
  last = Date.now();
}

/** The book is closed: whatever is opened next starts anew. */
export function closeReading() {
  last = null;
}

/** The reader has moved. The milliseconds read since the last time. */
export function turnReading(): number {
  const now = Date.now();
  const gap = last === null ? 0 : now - last;
  last = now;
  return gap > 0 && gap < MAX_GAP_MS ? gap : 0;
}

/** Time read, to go to the server. */
export function addUnsent(ms: number) {
  unsentMs += ms;
}

/** The whole seconds there are to send; they are the caller's from here. */
export function takeSeconds(): number {
  const seconds = Math.min(MAX_SECONDS, Math.floor(unsentMs / 1000));
  unsentMs -= seconds * 1000;
  return seconds;
}

/** They did not arrive. */
export function putBackSeconds(seconds: number) {
  unsentMs += seconds * 1000;
}
