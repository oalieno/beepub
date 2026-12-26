/**
 * Where the highlight menu stands: centred above its passage (x is the
 * middle, y the bottom edge: the menu is moved up and left by CSS), held
 * inside the reader's width, below the passage when there is no room.
 */

// Height fallbacks before the first render: the single action bar, or
// the two-pill stack (picker + actions) shown on an existing highlight.
const MENU_H = 44;
const MENU_H_STACKED = 96;

export function placeMenu(
  { x, y }: { x: number; y: number },
  menu: HTMLElement | null | undefined,
  readerWidth: number,
  stacked: boolean,
): { x: number; y: number } {
  const width = menu?.offsetWidth ?? 0;
  const height = menu?.offsetHeight || (stacked ? MENU_H_STACKED : MENU_H);
  return {
    // Centered via -translate-x-1/2; clamp once the width is measurable.
    x:
      width > 0
        ? Math.max(width / 2 + 8, Math.min(readerWidth - width / 2 - 8, x))
        : x,
    // Above the viewport → show below the selection instead.
    y: y < height + 8 ? y + height + 16 : y,
  };
}
