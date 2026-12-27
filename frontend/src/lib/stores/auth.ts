import { writable } from "svelte/store";
import { refreshAll } from "$app/navigation";
import { isNative } from "#lib/platform.ts";
import { authApi } from "#lib/api/auth.ts";
import { apiBase, replacingLogin, setServerUrl } from "#lib/api/client.ts";
import { versionMismatch } from "#lib/services/network.ts";
import { getServerUrl, serverOf } from "#lib/auth/connection.ts";
import {
  clearLogin,
  deviceToken,
  restoreLogin,
  storedLogin,
  storeDeviceToken,
  storeLogin,
  type Login,
} from "#lib/auth/tokens.ts";
import type { NewLogin, UserOut } from "#lib/types.ts";

const CACHED_USER_KEY = "cached-user";

/** Cache user info to Preferences for offline access (native only). */
async function cacheUser(user: UserOut): Promise<void> {
  if (!isNative()) return;
  try {
    const { Preferences } = await import("@capacitor/preferences");
    await Preferences.set({
      key: CACHED_USER_KEY,
      value: JSON.stringify(user),
    });
  } catch {
    // Best-effort caching
  }
}

/** Retrieve cached user from Preferences (native only). */
export async function getCachedUser(): Promise<UserOut | null> {
  if (!isNative()) return null;
  try {
    const { Preferences } = await import("@capacitor/preferences");
    const { value } = await Preferences.get({ key: CACHED_USER_KEY });
    if (!value) return null;
    return JSON.parse(value) as UserOut;
  } catch {
    return null;
  }
}

async function forgetCachedUser(): Promise<void> {
  if (!isNative()) return;
  try {
    const { Preferences } = await import("@capacitor/preferences");
    await Preferences.remove({ key: CACHED_USER_KEY });
  } catch {
    // ignore
  }
}

/** Keep the login a server has just given this device (the app; a
 *  browser has it in its cookies). `server` is the one that was asked:
 *  the app may have been connected to another one since. */
async function keepLogin(
  server: string,
  username: string,
  given: Partial<NewLogin>,
): Promise<void> {
  const { access_token: access, refresh_token: refresh } = given;
  if (access && refresh) await storeLogin({ server, access, refresh });
  if (given.device_token)
    await storeDeviceToken(server, username, given.device_token);
}

/** Have the server that gave a login end it. Both tokens go along: the
 *  access token may have run out, and either says which login it is. */
async function endLogin(login: Login): Promise<void> {
  try {
    await fetch(`${login.server}/api/auth/logout`, {
      method: "POST",
      headers: {
        ...(login.access ? { Authorization: `Bearer ${login.access}` } : {}),
        ...(login.refresh ? { "X-Refresh-Token": login.refresh } : {}),
      },
      signal: AbortSignal.timeout(10_000),
    });
  } catch {
    // It cannot be reached: the login ends there after going unused.
  }
}

interface AuthState {
  user: UserOut | null;
}

function createAuthStore() {
  const { subscribe, set, update } = writable<AuthState>({ user: null });

  return {
    subscribe,
    /** Null when the app was connected to another server before this one
     *  answered: then it is not signed in, to either. */
    signIn: async (
      username: string,
      password: string,
    ): Promise<UserOut | null> => {
      const server = serverOf(getServerUrl());
      const {
        access_token: access,
        refresh_token: refresh,
        device_token: device,
        ...rest
      } = await authApi.login(
        username,
        password,
        await deviceToken(server, username),
      );
      if (serverOf(getServerUrl()) !== server) {
        void endLogin({ server, access, refresh });
        return null;
      }
      await keepLogin(server, username, {
        access_token: access,
        refresh_token: refresh,
        device_token: device,
      });
      const user = rest as UserOut;
      set({ user });
      void cacheUser(user);
      return user;
    },
    /** Ends every login of this account and gives this device a new one,
     *  which it goes on with. */
    changePassword: async (
      username: string,
      current: string,
      next: string,
      options: { revokeApiTokens: boolean },
    ): Promise<void> => {
      const server = serverOf(getServerUrl());
      await replacingLogin(async () => {
        const given = await authApi.changePassword({
          current_password: current,
          new_password: next,
          revoke_api_tokens: options.revokeApiTokens,
        });
        await keepLogin(server, username, given);
      });
    },
    /** Use this server from now on (the app). A login stays with the
     *  server it is for: at another one, the app is signed out of it. */
    connectTo: async (url: string): Promise<void> => {
      // (A login kept by an older version does not say whose it is: the
      // server's the app is still connected to.)
      await restoreLogin();
      const login = storedLogin();
      const another = login?.server !== serverOf(url);
      if (another) {
        // (Not waited for: that server may be why the app leaves it.)
        if (login) void endLogin(login);
        set({ user: null });
        await clearLogin();
        await forgetCachedUser();
      }
      setServerUrl(url);
      // (/setup has asked this one for its version.)
      versionMismatch.set(null);
      if (another) await refreshAll(); // (page.data.user, as below)
    },
    logout: async () => {
      set({ user: null });
      // The server ends this login — it has to be told which one, so the
      // app's tokens go with the request before they are forgotten here.
      // (The browser's cookies go by themselves.)
      const login = isNative() ? storedLogin() : null;
      await clearLogin();
      await forgetCachedUser();
      if (login) await endLogin(login);
      else if (!isNative())
        await fetch(`${apiBase()}/auth/logout`, { method: "POST" }).catch(
          () => {},
        );
      // Rerun the layout loads: page.data.user is cached load output and
      // survives client-side navigation, so without this the app chrome
      // keeps rendering the logged-in shell until a full restart.
      await refreshAll();
    },
    setUser: (user: UserOut) => {
      update((s) => ({ ...s, user }));
      // Keeps the offline-start cache converged on the freshest shape —
      // a cache written by an older login() would otherwise serve an
      // incomplete user until the next login.
      cacheUser(user);
    },
  };
}

export const authStore = createAuthStore();
