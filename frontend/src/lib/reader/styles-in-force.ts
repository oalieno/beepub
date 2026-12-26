/**
 * WebKit does not always take a `<style>` just put into a section at
 * once: for a frame or two — a tenth of a second on a busy page — the
 * document is still set without it, and nothing that asks for a layout
 * brings it forward. A section read in that time shows the book's own
 * styles, not the reader's: one the reader had set vertical was taken for
 * a horizontal one, and laid out as such.
 *
 * So whoever adds styles to a section waits for them here before reading
 * anything from it.
 */

/** A section's stylesheets are in force by then, or it is read as it is. */
const PATIENCE_MS = 1000;

/** Null when the style is in force already (always, but in WebKit): the
 *  caller goes on in the same task. */
export function untilInForce(
  doc: Document,
  style: HTMLStyleElement,
): Promise<void> | null {
  const inForce = () =>
    !style.sheet || Array.from(doc.styleSheets).includes(style.sheet);
  if (inForce()) return null;
  const until = performance.now() + PATIENCE_MS;
  return (async () => {
    while (!inForce() && performance.now() < until)
      await new Promise((resolve) => setTimeout(resolve, 8));
  })();
}
