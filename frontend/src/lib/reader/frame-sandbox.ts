/**
 * The sandbox of the frames a book is shown in: the app's origin, which
 * the reader needs to measure and decorate them, and no scripts.
 *
 * Except in WebKit (Safari, and every browser on iOS): there a frame
 * without scripts does not call the reader's own event listeners either
 * (https://bugs.webkit.org/show_bug.cgi?id=218086) — no tap, no
 * selection. It is asked, not recognized by name: a WebKit with the bug
 * fixed gets the closed frame by itself. Where scripts must be allowed,
 * the policies keep the book's from running (inert.ts, vite.config.ts).
 */
const CLOSED = "allow-same-origin";
const WITH_SCRIPTS = "allow-same-origin allow-scripts";

let sandbox: string | undefined;

function listenersAreCalled(): boolean {
  const frame = document.createElement("iframe");
  frame.setAttribute("sandbox", CLOSED);
  frame.hidden = true;
  document.documentElement.append(frame);
  try {
    const doc = frame.contentDocument;
    let called = false;
    doc?.addEventListener("beepub-probe", () => (called = true));
    doc?.dispatchEvent(new Event("beepub-probe"));
    return called;
  } catch {
    return false;
  } finally {
    frame.remove();
  }
}

export function frameSandbox(): string {
  return (sandbox ??= listenersAreCalled() ? CLOSED : WITH_SCRIPTS);
}
