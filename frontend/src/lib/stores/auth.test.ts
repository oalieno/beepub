/**
 * The app's login, as the server sees it: which requests carry which
 * tokens, and to whom. The real `auth.ts`, `client.ts` and `tokens.ts`,
 * with a stand-in for the device and for the servers.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { get as valueOf } from "svelte/store";

const kept = new Map<string, string>();
let native = true;

vi.mock("$app/navigation", () => ({ refreshAll: async () => {} }));
vi.mock("#lib/platform.ts", () => ({ isNative: () => native }));
vi.mock("#lib/paraglide/messages.js", () => ({
  error_server_unreachable: () => "unreachable",
}));
vi.mock("#lib/api/errors", () => ({ errorMessage: () => null }));
vi.mock("#lib/services/network.ts", () => ({
  getIsOnline: () => true,
  reportServerReachable: () => {},
  reportServerUnreachable: () => {},
  versionMismatch: { set: () => {} },
}));
vi.mock("@capacitor/preferences", () => ({
  Preferences: {
    get: async ({ key }: { key: string }) => ({ value: kept.get(key) ?? null }),
    set: async ({ key, value }: { key: string; value: string }) =>
      void kept.set(key, value),
    remove: async ({ key }: { key: string }) => void kept.delete(key),
  },
}));

const working = new Map<string, string>();
vi.stubGlobal("localStorage", {
  getItem: (k: string) => working.get(k) ?? null,
  setItem: (k: string, v: string) => void working.set(k, v),
  removeItem: (k: string) => void working.delete(k),
});
const location = { pathname: "/profile", href: "/profile", replace: () => {} };
vi.stubGlobal("window", {
  Capacitor: { isNativePlatform: () => native },
  location,
});

interface Sent {
  method: string;
  url: string;
  headers: Record<string, string>;
}
const sent: Sent[] = [];
type Answer = Response | Promise<Response>;
let answer: (request: Sent) => Answer;
vi.stubGlobal("fetch", async (url: string, init: RequestInit = {}) => {
  const request = {
    method: init.method ?? "GET",
    url,
    headers: { ...(init.headers as Record<string, string>) },
  };
  sent.push(request);
  return answer(request);
});

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
const refused = () => json({ detail: "no" }, 401);

const { authStore } = await import("./auth");
const client = await import("#lib/api/client.ts");
const tokens = await import("#lib/auth/tokens.ts");

const HOME = "https://home.example";
const OTHER = "https://other.example";
const user = { id: "1", username: "reader", role: "user" };
const given = (n: string) => ({
  access_token: `access-${n}`,
  refresh_token: `refresh-${n}`,
  device_token: `device-${n}`,
});
const secrets = (requests: Sent[]) =>
  requests
    .map((r) => JSON.stringify(r.headers))
    .filter((h) => /access|refresh-|device/.test(h));
const settled = () => new Promise((r) => setTimeout(r, 5));

beforeEach(async () => {
  kept.clear();
  working.clear();
  native = true;
  location.href = "/profile";
  client.setServerUrl(HOME);
  answer = () => json({ ...user, ...given("1") });
  await authStore.signIn("reader", "password");
  await settled(); // (what is known of the user is kept without waiting)
  sent.length = 0;
});

describe("connecting the app to another server", () => {
  it("signs out of the old one, and sends its login nowhere else", async () => {
    answer = (r) => (r.url.startsWith(HOME) ? json({ ok: true }) : refused());
    await authStore.connectTo(OTHER);
    // What the sign-in page asks first.
    await client.get("/auth/registration-status").catch(() => {});
    await settled();

    const home = sent.filter((r) => r.url.startsWith(HOME));
    expect(home).toEqual([
      {
        method: "POST",
        url: `${HOME}/api/auth/logout`,
        headers: {
          Authorization: "Bearer access-1",
          "X-Refresh-Token": "refresh-1",
        },
      },
    ]);
    const other = sent.filter((r) => r.url.startsWith(OTHER));
    expect(other.length).toBeGreaterThan(0);
    expect(secrets(other)).toEqual([]);
    expect(tokens.storedLogin()).toBeNull();
    expect(valueOf(authStore).user).toBeNull();
    expect([...kept.keys()]).toEqual(["auth-devices"]);
  });

  it("does so with a login an older version kept, too", async () => {
    await tokens.clearLogin();
    working.set("token", "access-old");
    working.set("refresh_token", "refresh-old");
    answer = (r) => (r.url.startsWith(HOME) ? json({ ok: true }) : refused());
    await authStore.connectTo(OTHER);
    await tokens.restoreLogin(); // (as at the next start)
    await client.get("/auth/registration-status").catch(() => {});
    expect(secrets(sent.filter((r) => r.url.startsWith(OTHER)))).toEqual([]);
    expect(sent[0]).toMatchObject({
      url: `${HOME}/api/auth/logout`,
      headers: { "X-Refresh-Token": "refresh-old" },
    });
  });

  it("does not wait for an old server that cannot be reached", async () => {
    answer = (r) =>
      r.url.startsWith(HOME) ? new Promise<Response>(() => {}) : refused();
    await authStore.connectTo(OTHER);
    expect(client.getServerUrl()).toBe(OTHER);
    expect(tokens.storedLogin()).toBeNull();
  });

  it("keeps the login when it is the same server", async () => {
    await authStore.connectTo(`${HOME}/`);
    expect(tokens.accessToken()).toBe("access-1");
    expect(valueOf(authStore).user?.username).toBe("reader");
    expect(sent).toEqual([]);
  });

  it("does not send the login even if only the address was changed", async () => {
    answer = refused;
    client.setServerUrl(OTHER);
    await client.get("/libraries").catch(() => {});
    await client.refreshAccessToken();
    expect(secrets(sent)).toEqual([]);
  });

  it("does not take the late answer of the old server for the new one's", async () => {
    answer = () => json({ ok: true });
    await authStore.logout();
    let late: (r: Response) => void = () => {};
    answer = () => new Promise((resolve) => (late = resolve));
    const signingIn = authStore.signIn("reader", "password");
    await settled();
    answer = refused;
    await authStore.connectTo(OTHER);
    late(json({ ...user, ...given("2") }));
    expect(await signingIn).toBeNull();
    expect(tokens.storedLogin()).toBeNull();
    expect(valueOf(authStore).user).toBeNull();
  });
});

it("switching to this device's library and back keeps the login", async () => {
  client.switchAppMode("local");
  expect(client.isLocalMode()).toBe(true);
  client.switchAppMode("server");
  await tokens.restoreLogin();
  expect(tokens.accessToken()).toBe("access-1");
  expect(sent).toEqual([]);
});

describe("signing in and out of the app", () => {
  it("sends the refresh token too: the access token may have run out", async () => {
    answer = () => json({ ok: true });
    await authStore.logout();
    expect(sent[0].url).toBe(`${HOME}/api/auth/logout`);
    expect(sent[0].headers["X-Refresh-Token"]).toBe("refresh-1");
    expect(tokens.storedLogin()).toBeNull();
  });

  it("says at the next sign-in that it was here before", async () => {
    await authStore.logout();
    sent.length = 0;
    answer = () => json({ ...user, ...given("2") });
    await authStore.signIn("reader", "password");
    expect(sent[0].headers["X-Device-Token"]).toBe("device-1");
    await authStore.signIn("somebody", "password");
    expect(sent[1].headers["X-Device-Token"]).toBeUndefined();
  });

  it("leaves the tokens out of what the app knows about the user", () => {
    const known = JSON.stringify(valueOf(authStore).user);
    expect(known).toContain("reader");
    expect(known).not.toMatch(/access|refresh|device/);
    expect(kept.get("cached-user")).toBe(known);
  });
});

describe("changing the password", () => {
  const change = (options = { revokeApiTokens: true }) =>
    authStore.changePassword("reader", "old", "new", options);

  it("goes on with the login it is given", async () => {
    answer = () => json(given("2"));
    await change();
    expect(tokens.accessToken()).toBe("access-2");
    expect(tokens.refreshToken()).toBe("refresh-2");
  });

  it("keeps the login when the password was refused", async () => {
    answer = () => json({ detail: "wrong" }, 400);
    await expect(change()).rejects.toThrow();
    expect(tokens.accessToken()).toBe("access-1");
  });

  it("keeps the login with a server that gives no new one", async () => {
    answer = () => json({ ok: true });
    await change();
    expect(tokens.accessToken()).toBe("access-1");
  });

  it("has what is refused meanwhile asked again, not signed out", async () => {
    let done: (r: Response) => void = () => {};
    answer = (r) => {
      if (r.url.endsWith("/auth/change-password"))
        return new Promise((resolve) => (done = resolve));
      return r.headers.Authorization === "Bearer access-2"
        ? json({ fine: true })
        : refused();
    };
    const changing = change();
    // The server has ended the old login; its answer is on the way.
    const asked = client.get("/libraries");
    await settled();
    done(json(given("2")));
    await changing;
    expect(await asked).toEqual({ fine: true });
    expect(location.href).toBe("/profile");
    expect(sent.filter((r) => r.url.endsWith("/auth/refresh"))).toEqual([]);
  });

  it("renews its own access token first when that has run out", async () => {
    answer = (r) => {
      if (r.url.endsWith("/auth/refresh"))
        return json({ access_token: "access-1b" });
      return r.headers.Authorization === "Bearer access-1b"
        ? json(given("2"))
        : refused();
    };
    await change();
    expect(tokens.accessToken()).toBe("access-2");
  });
});

it("a browser keeps no token of its own", async () => {
  native = false;
  kept.clear();
  working.clear();
  answer = () => json({ ...user, ...given("3") });
  await authStore.signIn("reader", "password");
  answer = () => json(given("4"));
  await authStore.changePassword("reader", "old", "new", {
    revokeApiTokens: false,
  });
  answer = () => json({ ok: true });
  await authStore.logout();
  expect(working.size + kept.size).toBe(0);
  expect(secrets(sent)).toEqual([]);
  expect(sent.at(-1)).toMatchObject({
    method: "POST",
    url: "/api/auth/logout",
  });
});
