/**
 * What is on another site. Books, descriptions and notes come from
 * anywhere, and a picture or a font they name on the internet, fetched,
 * tells its site who is reading and when. Such things are not fetched.
 */

/** Whether `url`, as written in a page of the app, leads to another site.
 *  The app's own address, blobs and data do not. */
export function isOutside(url: string, page: string): boolean {
  try {
    const target = new URL(url.trim(), page);
    return (
      /^(https?|ftp):$/.test(target.protocol) &&
      target.origin !== new URL(page).origin
    );
  } catch {
    return false;
  }
}

/** CSS without the addresses in it that lead to other sites: each is left
 *  an empty one, so the rule it stands in still reads as a rule. */
export function withoutOutsideUrls(css: string, page: string): string {
  return css
    .replace(
      /(@import\s+)(["'])(.*?)\2/gi,
      (all, rule: string, _quote: string, url: string) =>
        isOutside(url, page) ? `${rule}""` : all,
    )
    .replace(
      /url\(\s*(?:"([^"]*)"|'([^']*)'|([^"')\s]*))\s*\)/gi,
      (all, a?: string, b?: string, c?: string) =>
        isOutside(a ?? b ?? c ?? "", page) ? 'url("")' : all,
    );
}
