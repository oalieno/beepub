import { beforeEach, describe, expect, it, vi } from "vitest";

const kept = new Map<string, string>();
let native = true;

vi.mock("#lib/platform.ts", () => ({ isNative: () => native }));
vi.mock("@capacitor/preferences", () => ({
  Preferences: {
    get: async ({ key }: { key: string }) => ({ value: kept.get(key) ?? null }),
    set: async ({ key, value }: { key: string; value: string }) => {
      kept.set(key, value);
    },
    remove: async ({ key }: { key: string }) => {
      kept.delete(key);
    },
  },
}));

const working = new Map<string, string>();
vi.stubGlobal("window", {});
vi.stubGlobal("localStorage", {
  getItem: (k: string) => working.get(k) ?? null,
  setItem: (k: string, v: string) => void working.set(k, v),
  removeItem: (k: string) => void working.delete(k),
});

const tokens = await import("./tokens");

const HOME = "https://home.example";
const login = { server: HOME, access: "a1", refresh: "r1" };

beforeEach(() => {
  kept.clear();
  working.clear();
  working.set("serverUrl", HOME);
  native = true;
});

describe("the app's login", () => {
  it("is kept in both places when signing in", async () => {
    await tokens.storeLogin(login);
    expect(tokens.accessToken()).toBe("a1");
    expect(tokens.refreshToken()).toBe("r1");
    expect(JSON.parse(kept.get("auth-login")!)).toEqual(login);
  });

  it("comes back at start-up after the system cleared the web view's storage", async () => {
    await tokens.storeLogin(login);
    working.delete("login");

    await tokens.restoreLogin();

    expect(tokens.accessToken()).toBe("a1");
    expect(tokens.refreshToken()).toBe("r1");
  });

  it("is given out for its own server only", async () => {
    await tokens.storeLogin(login);
    for (const other of [
      "https://other.example",
      "http://home.example",
      "https://home.example:8443",
      "https://home.example.other.example",
      "",
    ]) {
      working.set("serverUrl", other);
      expect(tokens.accessToken()).toBeNull();
      expect(tokens.refreshToken()).toBeNull();
    }
    // However its address is written.
    working.set("serverUrl", "https://HOME.example/");
    expect(tokens.accessToken()).toBe("a1");
  });

  it.each([
    ["the web view's storage", working, "token", "refresh_token"],
    ["the safety copy", kept, "auth-token", "auth-refresh-token"],
  ])(
    "from an older version is taken over from %s",
    async (_, storage, access, refresh) => {
      storage.set(access, "old-a");
      storage.set(refresh, "old-r");

      await tokens.restoreLogin();

      expect(tokens.accessToken()).toBe("old-a");
      expect(tokens.refreshToken()).toBe("old-r");
      expect(JSON.parse(kept.get("auth-login")!)).toEqual({
        server: HOME,
        access: "old-a",
        refresh: "old-r",
      });
      expect(storage.has(access) || storage.has(refresh)).toBe(false);
    },
  );

  it("keeps a renewed access token in both places", async () => {
    await tokens.storeLogin(login);
    await tokens.storeAccessToken("a2", "r1");
    expect(tokens.accessToken()).toBe("a2");
    expect(JSON.parse(kept.get("auth-login")!)).toEqual({
      ...login,
      access: "a2",
    });
  });

  it("does not take a renewed access token of a login it no longer has", async () => {
    // Asked for with the old login, answered when there is a new one.
    await tokens.storeLogin({ ...login, access: "new-a", refresh: "new-r" });
    await tokens.storeAccessToken("a2", "r1");
    expect(tokens.accessToken()).toBe("new-a");

    await tokens.clearLogin();
    await tokens.storeAccessToken("a2", "r1");
    expect(tokens.storedLogin()).toBeNull();
  });

  it("is gone from both places after signing out — and stays gone", async () => {
    await tokens.storeLogin(login);
    await tokens.clearLogin();
    await tokens.restoreLogin();
    expect(tokens.accessToken()).toBeNull();
    expect(tokens.refreshToken()).toBeNull();
    expect(kept.size).toBe(0);
  });

  it("does none of this on the web, where the login is cookies", async () => {
    native = false;
    working.clear();
    await tokens.storeLogin(login);
    await tokens.storeDeviceToken(HOME, "reader", "d1");
    await tokens.restoreLogin();
    expect(working.size).toBe(0);
    expect(kept.size).toBe(0);
  });
});

describe("what says the device was here before", () => {
  it("is kept by server and account, and stays when signing out", async () => {
    await tokens.storeLogin(login);
    await tokens.storeDeviceToken(HOME, "reader", "d1");
    await tokens.storeDeviceToken(HOME, "Reader", "d2");
    await tokens.storeDeviceToken("https://other.example", "reader", "d3");
    await tokens.clearLogin();
    expect(await tokens.deviceToken(HOME, "reader")).toBe("d1");
    expect(await tokens.deviceToken(HOME, "Reader")).toBe("d2");
    expect(await tokens.deviceToken(HOME, "somebody")).toBeNull();
  });
});
