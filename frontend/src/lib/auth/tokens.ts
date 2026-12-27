/**
 * Where the app keeps its login.
 *
 * On the web the login is two HttpOnly cookies and none of this applies.
 * The app keeps the tokens itself and sends them in headers.
 *
 * They are kept with the server they are for, as one record, and given
 * out only while the app is connected to that server: a login is never
 * sent to another one, whatever else goes wrong.
 *
 * It keeps the record in two places. `localStorage` is the working copy:
 * it can be read without waiting, which every request needs. But the
 * system may clear a web view's storage (when the device runs short of
 * space), and that used to sign the person out for no reason they could
 * see. So it is also written to Preferences — the app's own settings,
 * which the system leaves alone — and put back from there at start-up if
 * the working copy has gone.
 */
import { isNative } from "#lib/platform.ts";
import { getServerUrl, serverOf } from "./connection.ts";

export interface Login {
  /** `serverOf` its address. */
  server: string;
  access: string;
  refresh: string;
}

const WORKING = "login";
const KEPT = "auth-login";
/** What says that this device has signed in to an account before, by
 *  server and name. Not a login: it stays when signing out. */
const DEVICES = "auth-devices";

// Up to v0.20 each token was kept by itself, without its server.
const BEFORE = {
  access: { working: "token", kept: "auth-token" },
  refresh: { working: "refresh_token", kept: "auth-refresh-token" },
};

// Loaded once. (Held inside an object: a Capacitor plugin answers to any
// property name, `then` included, so a promise must never resolve to the
// plugin itself — it would be taken for another promise and never settle.)
let loaded: Promise<{
  store: typeof import("@capacitor/preferences").Preferences;
}> | null = null;

function preferences() {
  loaded ??= import("@capacitor/preferences").then((module) => ({
    store: module.Preferences,
  }));
  return loaded;
}

async function keep(key: string, value: string | null) {
  try {
    const { store } = await preferences();
    if (value === null) await store.remove({ key });
    else await store.set({ key, value });
  } catch {
    // The working copy still holds it; only the safety copy is missing.
  }
}

async function kept(key: string): Promise<string | null> {
  try {
    const { store } = await preferences();
    return (await store.get({ key })).value;
  } catch {
    return null;
  }
}

function parse(record: string | null): Login | null {
  try {
    return record ? (JSON.parse(record) as Login) : null;
  } catch {
    return null;
  }
}

/** The login the app holds, for whichever server it is. */
export function storedLogin(): Login | null {
  return parse(localStorage.getItem(WORKING));
}

/** The login for the server the app is connected to. */
function login(): Login | null {
  const stored = storedLogin();
  return stored?.server === serverOf(getServerUrl()) ? stored : null;
}

export function accessToken(): string | null {
  return login()?.access || null;
}

export function refreshToken(): string | null {
  return login()?.refresh || null;
}

/** A new login. The working copy is written before this returns; the
 *  promise is the safety copy. */
export function storeLogin(login: Login): Promise<void> {
  if (!isNative()) return Promise.resolve();
  const record = JSON.stringify(login);
  localStorage.setItem(WORKING, record);
  return keep(KEPT, record);
}

/** The access token has been renewed, with this refresh token — unless
 *  the login has been replaced or given up while that was under way. */
export function storeAccessToken(
  access: string,
  refresh: string,
): Promise<void> {
  const stored = storedLogin();
  if (stored?.refresh !== refresh) return Promise.resolve();
  return storeLogin({ ...stored, access });
}

/** Signed out. */
export async function clearLogin(): Promise<void> {
  if (!isNative()) return;
  localStorage.removeItem(WORKING);
  await keep(KEPT, null);
}

/** At start-up: put the working copy back if it has gone. A login from an
 *  older version is taken over, as the connected server's. */
export async function restoreLogin(): Promise<void> {
  if (!isNative()) return;
  const working = localStorage.getItem(WORKING);
  const safe = await kept(KEPT);
  if (working) {
    if (working !== safe) await keep(KEPT, working);
  } else if (safe) {
    localStorage.setItem(WORKING, safe);
  } else {
    const [access, refresh] = await Promise.all(
      [BEFORE.access, BEFORE.refresh].map(
        async (at) => localStorage.getItem(at.working) || (await kept(at.kept)),
      ),
    );
    if (!access && !refresh) return;
    await storeLogin({
      server: serverOf(getServerUrl()),
      access: access ?? "",
      refresh: refresh ?? "",
    });
  }
  for (const at of [BEFORE.access, BEFORE.refresh]) {
    localStorage.removeItem(at.working);
    await keep(at.kept, null);
  }
}

async function devices(): Promise<Record<string, string>> {
  try {
    return JSON.parse((await kept(DEVICES)) ?? "{}");
  } catch {
    return {};
  }
}

const account = (server: string, username: string) => `${server} ${username}`;

/** To send along when signing in: guesses made elsewhere at this
 *  account's password then do not hold up this device. */
export async function deviceToken(
  server: string,
  username: string,
): Promise<string | null> {
  if (!isNative()) return null;
  return (await devices())[account(server, username)] ?? null;
}

export async function storeDeviceToken(
  server: string,
  username: string,
  token: string,
): Promise<void> {
  if (!isNative()) return;
  const all = { ...(await devices()), [account(server, username)]: token };
  await keep(DEVICES, JSON.stringify(all));
}
