/**
 * Reactive connectivity store for Capacitor.
 *
 * Three independent signals feed `isOnline`:
 * - networkConnected: the device has a network (@capacitor/network)
 * - serverReachable: the configured API server actually answers, tracked
 *   from fetch failures in the api client. A reachable internet with an
 *   unreachable server (NAS powered off, wrong network) must behave
 *   exactly like being offline — only downloaded content is usable.
 * - versionMismatch: the server and this app are too far apart in version
 *   to work together (`versions.ts`). Nothing is read from or written to
 *   such a server either: what was read waits on the device.
 *
 * Recovery paths (iOS suspends JS timers in the background, and the
 * network plugin can fire "connected" before DNS is actually usable, so
 * no single mechanism is enough):
 * - a probe burst (0s/3s/10s) whenever the network reports back
 * - the same burst when the app returns to the foreground
 * - a 20s interval while unreachable
 * - checkServerNow() for an explicit user-triggered retry
 * The version comes with the same probe, and is also asked for at launch
 * and, once an hour at most, on returning to the foreground.
 *
 * No-op on web (always reports online): there the app itself is served
 * by the same server, so "server down" means the page never loaded.
 */
import { writable, derived, get } from "svelte/store";
import { isNative } from "#lib/platform.ts";
import { findMismatch, type VersionMismatch } from "./versions";

export const networkConnected = writable(true);
const serverReachable = writable(true);
export const versionMismatch = writable<VersionMismatch | null>(null);

export const isOnline = derived(
  [networkConnected, serverReachable, versionMismatch],
  ([network, server, mismatch]) => network && server && !mismatch,
);

const VERSION_CHECK_INTERVAL_MS = 60 * 60 * 1000;
let versionCheckedAt = 0;

let initialized = false;
let probeTimer: ReturnType<typeof setInterval> | null = null;
let burstTimers: ReturnType<typeof setTimeout>[] = [];

export async function initNetworkWatcher(): Promise<void> {
  if (initialized || !isNative()) return;
  initialized = true;

  const { Network } = await import("@capacitor/network");
  const status = await Network.getStatus();
  networkConnected.set(status.connected);

  Network.addListener("networkStatusChange", (s) => {
    networkConnected.set(s.connected);
    if (s.connected && !get(serverReachable)) {
      probeBurst();
    }
  });

  // App returning to the foreground: suspended timers may not have run
  // and networkStatusChange events may have been missed — re-read the
  // network state and probe.
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState !== "visible") return;
    void Network.getStatus().then((s) => {
      networkConnected.set(s.connected);
      if (s.connected && !get(serverReachable)) {
        probeBurst();
      } else if (
        get(versionMismatch) ||
        Date.now() - versionCheckedAt > VERSION_CHECK_INTERVAL_MS
      ) {
        void checkVersion();
      }
    });
  });

  await checkVersion();
}

/** (Not in local mode, which has no traffic with the server.) */
async function checkVersion(): Promise<void> {
  const { hasServerUrl, isLocalMode } = await import("#lib/api/client.ts");
  if (hasServerUrl() && !isLocalMode()) await probeServer();
}

export function getIsOnline(): boolean {
  return get(isOnline);
}

/**
 * Whether the connection is one to fetch over unasked — what the reader
 * brings in ahead of the page so a book can be read on without it. The
 * one place the rule is written: always, unless the browser says the
 * user wants data saved. What is brought in is text, a few megabytes at
 * most, and a reader on a cellular connection is the one most likely to
 * lose it. (The app has no word on the system's Low Data Mode: the
 * network plugin does not pass it on.)
 */
export function backgroundFetchAllowed(): boolean {
  const connection = (
    navigator as Navigator & { connection?: { saveData?: boolean } }
  ).connection;
  return !connection?.saveData;
}

/**
 * User-triggered connectivity check (the retry button on offline
 * screens). Re-reads the device network state, probes the server once,
 * and returns whether the app is online afterwards.
 */
export async function checkServerNow(): Promise<boolean> {
  if (!isNative()) return true;
  try {
    const { Network } = await import("@capacitor/network");
    const status = await Network.getStatus();
    networkConnected.set(status.connected);
  } catch {
    // plugin unavailable — trust the current value
  }
  if (get(networkConnected) && !get(isOnline)) {
    await probeServer();
  }
  return getIsOnline();
}

/** Called by the api client whenever the server answered (any HTTP status). */
export function reportServerReachable(): void {
  if (!get(serverReachable)) {
    serverReachable.set(true);
  }
  stopProbe();
}

/** Called by the api client when a request failed at the network level. */
export function reportServerUnreachable(): void {
  if (!isNative()) return;
  if (get(serverReachable)) {
    serverReachable.set(false);
  }
  startProbe();
}

async function probeServer(): Promise<void> {
  // Dynamic import to avoid a static cycle with the api client.
  const { apiBase } = await import("#lib/api/client.ts");
  const server = apiBase();
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 5000);
  try {
    const res = await fetch(`${server}/health`, {
      signal: controller.signal,
    });
    if (res.ok) {
      const health: unknown = await res.json().catch(() => null);
      // (Connected to another one meanwhile: this answer is not its.)
      if (apiBase() !== server) return;
      versionCheckedAt = Date.now();
      versionMismatch.set(findMismatch(health));
      reportServerReachable();
    }
  } catch {
    // still unreachable — keep probing
  } finally {
    clearTimeout(timeout);
  }
}

/** Probe now, then again shortly after — right after a network change
 *  iOS often reports connected before name resolution actually works. */
function probeBurst(): void {
  for (const t of burstTimers) clearTimeout(t);
  burstTimers = [];
  void probeServer();
  for (const delay of [3000, 10000]) {
    burstTimers.push(
      setTimeout(() => {
        if (!get(serverReachable) && get(networkConnected)) {
          void probeServer();
        }
      }, delay),
    );
  }
}

function startProbe(): void {
  if (probeTimer) return;
  probeTimer = setInterval(() => {
    if (get(networkConnected)) {
      void probeServer();
    }
  }, 20000);
}

function stopProbe(): void {
  if (probeTimer) {
    clearInterval(probeTimer);
    probeTimer = null;
  }
  for (const t of burstTimers) clearTimeout(t);
  burstTimers = [];
}
