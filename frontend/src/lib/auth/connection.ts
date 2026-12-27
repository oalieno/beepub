/** The server the app is connected to. On the web there is nothing to
 *  choose: the page comes from the server it uses. */
export const SERVER_URL_KEY = "serverUrl";

export function getServerUrl(): string {
  if (typeof window !== "undefined") {
    const stored = localStorage.getItem(SERVER_URL_KEY);
    if (stored) return stored;
  }
  return import.meta.env.VITE_API_BASE || "";
}

export function hasServerUrl(): boolean {
  if (typeof window !== "undefined") {
    return !!localStorage.getItem(SERVER_URL_KEY);
  }
  return !!(import.meta.env.VITE_API_BASE as string);
}

/** Which server an address is of: scheme, host and port. A login belongs
 *  to one of these (`tokens.ts`). */
export function serverOf(url: string): string {
  try {
    return new URL(url).origin;
  } catch {
    return url;
  }
}
