/**
 * Which app goes with which server.
 *
 * The two are updated apart: the app by the App Store, a server when its
 * owner gets to it. Each says the oldest of the other it works with, and
 * the app, which asks (`network.ts`), does the comparing. On the web there
 * is nothing to compare: the page comes from the server it uses.
 *
 * - `MIN_SERVER_VERSION`, here: raise it when the app needs something that
 *   older servers do not have and cannot do without it. A feature that can
 *   simply be left out on an older server is no reason to.
 * - `MIN_APP_VERSION`, in backend/app/main.py: raise it when the API
 *   changes so that older apps no longer work. Adding to the API is no
 *   reason to, and is the way to change it.
 */
import * as m from "#lib/paraglide/messages.js";

/** (As released: before raising it, try the app against that version.) */
export const MIN_SERVER_VERSION = "0.18.0";

/** The version in the App Store, from the Xcode project (vite.config.ts). */
export const APP_VERSION: string = import.meta.env.VITE_APP_VERSION ?? "";

/** One of the two is too old for the other, and which. */
export interface VersionMismatch {
  update: "server" | "app";
  /** The oldest version that will do. */
  needed: string;
  /** What there is now; null when a server is too old to say. */
  current: string | null;
}

function numbers(version: string): number[] | null {
  const match = /^v?(\d+)\.(\d+)(?:\.(\d+))?/.exec(version);
  return match && match.slice(1).map((n) => Number(n ?? 0));
}

/** Whether `version` came before `other`. One without a number ("dev",
 *  "edge": built from the source) is taken to be new enough. */
export function isOlder(version: string, other: string): boolean {
  const a = numbers(version);
  const b = numbers(other);
  if (!a || !b) return false;
  const differs = a.findIndex((n, i) => n !== b[i]);
  return differs !== -1 && a[differs] < b[differs];
}

/** What a server's /api/health says about it and this app. */
export function findMismatch(
  health: unknown,
  app: string = APP_VERSION,
): VersionMismatch | null {
  if (typeof health !== "object" || health === null) return null;
  const { status, version, min_app_version } = health as Record<
    string,
    unknown
  >;
  // (Something else that answers at this address, such as a proxy.)
  if (status !== "ok") return null;
  const current = typeof version === "string" ? version : null;
  if (current === null || isOlder(current, MIN_SERVER_VERSION))
    return { update: "server", needed: MIN_SERVER_VERSION, current };
  if (typeof min_app_version === "string" && isOlder(app, min_app_version))
    return { update: "app", needed: min_app_version, current: app };
  return null;
}

export function mismatchTitle({ update }: VersionMismatch): string {
  return update === "server"
    ? m.version_server_old_title()
    : m.version_app_old_title();
}

export function mismatchHint(mismatch: VersionMismatch): string {
  const { update, needed, current } = mismatch;
  if (update === "app")
    return m.version_app_old_hint({ needed, current: current ?? "" });
  return current === null
    ? m.version_server_unknown_hint({ needed })
    : m.version_server_old_hint({ needed, current });
}
