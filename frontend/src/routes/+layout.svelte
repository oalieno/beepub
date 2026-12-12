<script lang="ts">
  import "../app.css";
  // The app's own type is served with it, not asked of a font service:
  // a self-hosted library opens without one.
  import "@fontsource-variable/inter/wght.css";
  import "@fontsource-variable/playfair-display/wght.css";
  import { browser } from "$app/env";
  import { onMount } from "svelte";
  import { goto } from "$app/navigation";
  import { page } from "$app/state";
  import { authStore } from "#lib/stores/auth.ts";
  import { isNative } from "#lib/platform.ts";
  import { hasServerUrl, isLocalMode } from "#lib/api/client.ts";
  import { initNetworkWatcher } from "#lib/services/network.ts";
  import {
    initReadingSync,
    linkAndSyncAll,
  } from "#lib/services/readingSync.ts";
  import Toast from "#lib/components/Toast.svelte";
  import ConfirmDialog from "#lib/components/ConfirmDialog.svelte";
  import SplashIntro from "#lib/components/SplashIntro.svelte";
  import OpenedFilesDialog from "#lib/components/OpenedFilesDialog.svelte";
  import ZhUploadPrompt from "#lib/components/ZhUploadPrompt.svelte";
  import { SplashScreen } from "@capacitor/splash-screen";
  import type { Snippet } from "svelte";
  import type { UserOut } from "#lib/types.ts";

  let {
    data,
    children,
  }: {
    data: { user: UserOut | null };
    children: Snippet;
  } = $props();

  // The app's launch: the native launch screen is plain cream; the intro
  // overlay (same cream) takes over from it here and plays once per cold
  // start while the app loads underneath.
  let showIntro = $state(browser && isNative());

  onMount(() => {
    // The router listens for Back once this first mount is done; until
    // then app.html does.
    setTimeout(() => document.documentElement.setAttribute("data-started", ""));
    if (isNative())
      void SplashScreen.hide({ fadeOutDuration: 0 }).catch(() => {});
    initNetworkWatcher();
    initReadingSync();
    // The Chinese serif comes in a hundred slices, each fetched only for
    // the characters a page uses. The list of them is long, so it is
    // asked for once the page is up rather than held up for.
    void import("@fontsource-variable/noto-serif-tc/wght.css");
  });

  $effect(() => {
    if (browser && data.user) {
      authStore.setUser(data.user);
    }
  });

  // Local-book sync fires when a user appears — cold start rehydrate and
  // fresh login both land here (login routes through authStore too).
  let prevUser: unknown = null;
  $effect(() => {
    const user = $authStore.user;
    if (
      browser &&
      user &&
      !prevUser &&
      isNative() &&
      !isLocalMode() &&
      hasServerUrl()
    ) {
      void linkAndSyncAll({ force: true });
    }
    prevUser = user;
  });

  // Clean up stale localStorage token in web mode (only native uses Bearer auth)
  $effect(() => {
    if (browser && !isNative() && localStorage.getItem("token")) {
      localStorage.removeItem("token");
    }
  });

  // Local mode only works on pages that don't need a server: home, the
  // shelf, OPDS catalogs, setup (to connect later), the mode switcher,
  // and the reader for local books.
  function isLocalPath(path: string): boolean {
    return (
      path === "/" ||
      path.startsWith("/local") ||
      path.startsWith("/catalogs") ||
      path === "/setup" ||
      path === "/mode" ||
      /^\/books\/[^/]+\/read/.test(path)
    );
  }

  // The device's own pages belong to the local library; in the server
  // library an old link or back entry to one lands on the libraries.
  function isDeviceOnlyPath(path: string): boolean {
    return path.startsWith("/local");
  }

  // Client-side route guards for SPA (Capacitor) mode
  let nativeReady = $state(!isNative());
  $effect(() => {
    if (browser && isNative() && page.url) {
      const path = page.url.pathname;
      if (isLocalMode()) {
        if (!isLocalPath(path)) {
          goto("/");
          return;
        }
      } else if (!hasServerUrl()) {
        // Nothing configured yet — the mode page IS first-run: pick a
        // mode (its server card leads to /setup for the URL).
        if (path !== "/setup" && path !== "/mode") {
          goto("/mode");
          return;
        }
      } else if (!$authStore.user && path !== "/login" && path !== "/setup") {
        goto("/login");
        return;
      } else if (isDeviceOnlyPath(path)) {
        goto("/libraries", { replace: true });
        return;
      }
      nativeReady = true;
    }
  });
</script>

{#if nativeReady}
  <div class="min-h-screen bg-background text-foreground">
    {@render children()}
  </div>
  <Toast />
  <ConfirmDialog />
  <!-- Books opened from Files / the share sheet, on any page including
       the reader. Before sign-in they wait in the inbox. -->
  {#if isLocalMode() || $authStore.user}
    <OpenedFilesDialog />
  {/if}
  <!-- Asked after an upload with Simplified Chinese books, on any page. -->
  {#if $authStore.user}
    <ZhUploadPrompt />
  {/if}
{/if}
{#if showIntro}
  <SplashIntro ondone={() => (showIntro = false)} />
{/if}
