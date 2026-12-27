<script lang="ts">
  import { onMount } from "svelte";
  import { goto } from "$app/navigation";
  import { page } from "$app/state";
  import { toastStore } from "#lib/stores/toast.ts";
  import { authStore } from "#lib/stores/auth.ts";
  import { activeLibrary } from "#lib/stores/activeLibrary.ts";
  import { authedSrc } from "#lib/actions/authedSrc.ts";
  import * as Select from "#lib/components/ui/select/index.ts";
  import { librariesApi } from "#lib/api/libraries.ts";
  import { blockedMessage } from "#lib/api/errors.ts";
  import { outboundApi } from "#lib/api/outbound.ts";
  import { UserRole, type LibraryOut } from "#lib/types.ts";
  import { Button } from "#lib/components/ui/button/index.ts";
  import { Input } from "#lib/components/ui/input/index.ts";
  import BackButton from "#lib/components/BackButton.svelte";
  import {
    BookCheck,
    BookOpen,
    Check,
    ChevronRight,
    Download,
    Loader2,
    Lock,
    RefreshCw,
    Rss,
    Search,
  } from "@lucide/svelte";
  import { BookGridSkeleton } from "#lib/components/skeletons/index.ts";
  import * as m from "#lib/paraglide/messages.js";
  import {
    credentialsOf,
    fetchFeed,
    fetchSearchTemplate,
    OpdsError,
    type OpdsCredentials,
  } from "#lib/opds/client.ts";
  import {
    buildSearchUrl,
    type OpdsBookEntry,
    type OpdsEntry,
    type OpdsFeed,
  } from "#lib/opds/parse.ts";
  import type { OpdsCoverLoader } from "#lib/opds/covers.ts";
  import {
    catalogSide,
    getCatalog,
    saveCatalog,
    type CatalogInfo,
  } from "#lib/opds/catalogs.ts";
  import {
    catalogItemKey,
    catalogItemStates,
    enqueueCatalogBook,
  } from "#lib/opds/queue.ts";
  import {
    fetchServerFeed,
    fetchServerSearchTemplate,
    importableDownload,
    serverImageUrl,
  } from "#lib/opds/serverCatalogs.ts";

  const catalogId = page.params.id ?? "";
  // Device catalogs download onto the device; server catalogs import into
  // a server library, fetched through the server.
  const side = catalogSide();
  const isAdmin = $derived($authStore.user?.role === UserRole.Admin);
  const canImport = $derived(
    side === "device" || isAdmin || !!$authStore.user?.can_upload,
  );

  let catalog = $state<CatalogInfo | null>(null);
  let notFound = $state(false);
  let feedTitle = $state("");
  let entries = $state<OpdsEntry[]>([]);
  let nextUrl = $state<string | null>(null);
  let searchDescUrl = $state<string | null>(null);
  let loading = $state(true);
  let loadingMore = $state(false);
  // What the page says of each of these; "generic" for any other.
  const EXPLAINED = ["auth", "blocked", "outside"] as const;
  type Explained = (typeof EXPLAINED)[number];
  let error = $state<Explained | "generic" | null>(null);
  // Where the server did not connect, when that is what is wrong.
  let blocked = $state<OpdsError["blocked"]>(undefined);
  let allowing = $state(false);
  let searchTerms = $state("");
  let searchBusy = $state(false);
  // Covers that failed to load show the placeholder instead.
  let brokenCovers = $state<Record<string, true>>({});
  // entry.key → data URI, filled lazily for credentialed catalogs.
  let coverSrcs = $state<Record<string, string>>({});

  // Cached per page session; plain vars — nothing renders from them.
  let searchTemplate: string | null = null;
  let coverLoader: OpdsCoverLoader | null = null;
  let loadToken = 0;

  function creds(): OpdsCredentials | undefined {
    return catalog ? credentialsOf(catalog) : undefined;
  }

  function loadFeedFrom(target: string): Promise<OpdsFeed> {
    return side === "device"
      ? fetchFeed(target, creds())
      : fetchServerFeed(catalogId, target);
  }

  // Credentialed device catalogs load covers through the transport (plain
  // <img> can't send Basic auth); public ones use the URL directly.
  // Server catalogs always go through the server.
  const credentialed = $derived(side === "device" && !!catalog?.hasCredentials);

  function coverOf(entry: OpdsBookEntry): string | undefined {
    // Server: the full cover, which the server cuts to card size —
    // thumbnails are often ~100px wide (Gutenberg), too small for a card.
    if (side === "server") {
      const url = entry.coverUrl ?? entry.thumbnailUrl;
      return url && serverImageUrl(catalogId, url);
    }
    // Device: thumbnail first, fetched over the phone's own connection.
    const url = entry.thumbnailUrl ?? entry.coverUrl;
    return credentialed ? coverSrcs[entry.key] : url;
  }

  /** The name of the file a tap would fetch, as the feed calls it. */
  function variantOf(entry: OpdsBookEntry): string | undefined {
    if (side === "server") return importableDownload(entry)?.title;
    return entry.downloads.find((d) => d.href === entry.epubUrl)?.title;
  }

  function downloadable(entry: OpdsBookEntry): boolean {
    return side === "device" ? !!entry.epubUrl : !!importableDownload(entry);
  }

  const navEntries = $derived(entries.filter((e) => e.kind === "nav"));
  const bookEntries = $derived(
    entries.filter((e) => e.kind === "book") as OpdsBookEntry[],
  );

  // Where in the catalog a page is. OPDS moves by the links each feed
  // hands out (next pages, searches), so the page is named by its feed
  // URL — kept to the path when it's on the catalog's own host.
  function feedHref(url: string): string {
    let feed = url;
    try {
      const target = new URL(url);
      if (catalog && target.origin === new URL(catalog.url).origin)
        feed = target.pathname + target.search;
    } catch {
      // not a URL we can shorten; keep it whole
    }
    return `/catalogs/${catalogId}?feed=${encodeURIComponent(feed)}`;
  }

  /** The feed this page shows, absolute; null at the catalog's root. */
  function currentFeed(): string | null {
    const feed = page.url.searchParams.get("feed");
    if (!feed || !catalog) return null;
    try {
      return new URL(feed, catalog.url).toString();
    } catch {
      return null;
    }
  }

  function loadCovers(list: OpdsEntry[]) {
    const loader = coverLoader;
    if (!loader) return;
    for (const entry of list) {
      if (entry.kind !== "book") continue;
      const url = entry.thumbnailUrl ?? entry.coverUrl;
      if (!url || coverSrcs[entry.key]) continue;
      void loader.load(url).then((uri) => {
        if (uri) coverSrcs = { ...coverSrcs, [entry.key]: uri };
      });
    }
  }

  // A bare server origin — the mental model from connecting the app to a
  // BeePub server — serves the web app's HTML, not a feed. Both BeePub and
  // calibre-web keep their catalog at /opds, so on a parse failure at the
  // catalog root with no path, probe /opds once and persist the fix.
  async function probeOpdsPath(
    err: unknown,
    target: string,
  ): Promise<OpdsFeed | null> {
    if (page.url.searchParams.get("feed")) return null; // catalog roots only
    if (!(err instanceof OpdsError) || err.kind !== "parse") return null;
    const cat = catalog;
    if (!cat) return null;
    // Only whoever manages the list can fix its URL.
    const canPersist = side === "device" || isAdmin;
    let probeUrl: string;
    try {
      const url = new URL(target);
      if (url.pathname !== "/" && url.pathname !== "") return null;
      probeUrl = `${url.origin}/opds`;
    } catch {
      return null;
    }
    try {
      const feed = await loadFeedFrom(probeUrl);
      if (!canPersist) return feed;
      const updated = await saveCatalog(side, cat.id, {
        name: cat.name,
        url: probeUrl,
        username: cat.username ?? undefined,
        // Device: the stored one. Server: omitted keeps it.
        password: cat.password ?? undefined,
      });
      // Triggers one redundant refetch via the $effect — once, on the
      // visit that heals the URL.
      if (updated) catalog = updated;
      return feed;
    } catch {
      return null;
    }
  }

  async function loadFeed(target: string) {
    const token = ++loadToken;
    loading = true;
    error = null;
    try {
      let feed: OpdsFeed;
      try {
        feed = await loadFeedFrom(target);
      } catch (err) {
        const probed = await probeOpdsPath(err, target);
        if (!probed) throw err;
        feed = probed;
      }
      if (token !== loadToken) return; // superseded by a newer navigation
      feedTitle = feed.title;
      entries = feed.entries;
      nextUrl = feed.nextUrl ?? null;
      searchDescUrl = feed.searchDescUrl ?? null;
      loadCovers(feed.entries);
    } catch (err) {
      if (token !== loadToken) return;
      error =
        (err instanceof OpdsError && EXPLAINED.find((k) => k === err.kind)) ||
        "generic";
      blocked = err instanceof OpdsError ? err.blocked : undefined;
    } finally {
      if (token === loadToken) loading = false;
    }
  }

  /** An admin's yes to the host that was blocked. */
  async function allowHost(host: string) {
    if (allowing) return;
    allowing = true;
    try {
      await outboundApi.allow(host);
      const target = currentFeed() ?? catalog?.url;
      if (target) void loadFeed(target);
    } catch (err) {
      toastStore.error((err as Error).message);
    } finally {
      allowing = false;
    }
  }

  function whyNot(err: unknown): string {
    return err instanceof OpdsError && err.blocked
      ? blockedMessage(err.blocked)
      : m.catalogs_feed_error();
  }

  async function loadMore() {
    if (!nextUrl || loadingMore) return;
    loadingMore = true;
    try {
      const feed = await loadFeedFrom(nextUrl);
      entries = [...entries, ...feed.entries];
      nextUrl = feed.nextUrl ?? null;
      loadCovers(feed.entries);
    } catch (err) {
      toastStore.error(whyNot(err));
    } finally {
      loadingMore = false;
    }
  }

  // --- Fetching books ---
  //
  // The queue lives in $lib/opds/queue so it outlives this page; each card
  // reads its book's state from there, and the transfer panel reports.
  function requestDownload(entry: OpdsBookEntry) {
    if (!downloadable(entry) || !catalog) return;
    if (side === "server") {
      if (!importLibrary) return;
      enqueueCatalogBook({
        side,
        catalogId,
        entry,
        libraryId: importLibrary,
      });
    } else {
      enqueueCatalogBook({
        side,
        catalogId,
        entry,
        auth: creds(),
      });
    }
  }

  async function handleSearch(e: Event) {
    e.preventDefault();
    const terms = searchTerms.trim();
    if (!terms || searchBusy) return;
    if (!searchTemplate) {
      if (!searchDescUrl) return;
      searchBusy = true;
      try {
        searchTemplate =
          side === "device"
            ? await fetchSearchTemplate(searchDescUrl, creds())
            : await fetchServerSearchTemplate(catalogId, searchDescUrl);
      } catch (err) {
        toastStore.error(whyNot(err));
        return;
      } finally {
        searchBusy = false;
      }
      if (!searchTemplate) {
        toastStore.error(m.catalogs_feed_error());
        return;
      }
    }
    goto(feedHref(buildSearchUrl(searchTemplate, terms)));
  }

  // --- Import target (server) ---
  //
  // Where imports land: the libraries that take uploads (Calibre ones are
  // read-only). Starts at the active library when it can, else the last
  // pick, else the first.
  const IMPORT_LIBRARY_KEY = "opds-import-library";
  let importLibraries = $state<LibraryOut[]>([]);
  let importLibrary = $state<string | null>(null);

  async function loadImportLibraries() {
    if (side !== "server" || !canImport) return;
    try {
      importLibraries = (await librariesApi.list()).filter(
        (l) => !l.calibre_path,
      );
    } catch {
      importLibraries = [];
    }
    let remembered: string | null = null;
    try {
      remembered = localStorage.getItem(IMPORT_LIBRARY_KEY);
    } catch {
      // storage unavailable
    }
    const ids = importLibraries.map((l) => l.id);
    importLibrary =
      [$activeLibrary, remembered].find((id) => id && ids.includes(id)) ??
      ids[0] ??
      null;
  }

  function pickImportLibrary(id: string) {
    importLibrary = id;
    try {
      localStorage.setItem(IMPORT_LIBRARY_KEY, id);
    } catch {
      // storage unavailable
    }
  }

  onMount(async () => {
    let found: CatalogInfo | null = null;
    try {
      found = await getCatalog(side, catalogId);
    } catch {
      error = "generic";
      loading = false;
      return;
    }
    if (!found) {
      notFound = true;
      loading = false;
      return;
    }
    const signIn = side === "device" ? credentialsOf(found) : undefined;
    if (signIn) {
      const { OpdsCoverLoader } = await import("#lib/opds/covers.ts");
      coverLoader = new OpdsCoverLoader(signIn);
    }
    catalog = found;
    void loadImportLibraries();
  });

  // Reload on every feed navigation (the component is reused across
  // same-route gotos). Reads are synchronous so both the query param and
  // the catalog are tracked.
  $effect(() => {
    const target = currentFeed() ?? catalog?.url;
    if (!catalog || !target) return;
    void loadFeed(target);
  });
</script>

<svelte:head>
  <title>{catalog ? catalog.name : m.catalogs_page_title()}</title>
</svelte:head>

<div class="max-w-5xl mx-auto px-6 sm:px-8 py-6">
  <div class="mb-4">
    {#if page.url.searchParams.get("feed")}
      <!-- Deeper in the catalog: back walks the feed history. -->
      <BackButton
        href={`/catalogs/${catalogId}`}
        label={catalog?.name ?? m.nav_catalogs()}
        onclick={() => history.back()}
      />
    {:else}
      <BackButton href="/catalogs" label={m.nav_catalogs()} />
    {/if}
  </div>

  {#if loading}
    <BookGridSkeleton count={6} />
  {:else if notFound}
    <div class="bg-card card-soft rounded-2xl p-12 text-center">
      <Rss class="mx-auto mb-4 text-muted-foreground/30" size={48} />
      <p class="text-muted-foreground text-lg">{m.catalogs_feed_error()}</p>
    </div>
  {:else if error}
    <div class="bg-card card-soft rounded-2xl p-12 text-center">
      {#if error === "auth"}
        <Lock class="mx-auto mb-4 text-muted-foreground/30" size={48} />
        <p class="text-muted-foreground text-lg mb-6">
          {m.catalogs_auth_error()}
        </p>
        {#if side === "device" || isAdmin}
          <Button
            variant="outline"
            class="rounded-xl"
            onclick={() => goto("/catalogs")}
          >
            {m.catalogs_edit()}
          </Button>
        {/if}
      {:else if error === "blocked" && blocked}
        {@const { host, reason, redirected } = blocked}
        <Lock class="mx-auto mb-4 text-muted-foreground/30" size={48} />
        <p class="text-foreground text-lg font-medium mb-2">
          {redirected
            ? m.catalogs_redirect_title()
            : reason === "never"
              ? m.catalogs_never_title()
              : m.catalogs_private_title()}
        </p>
        <p class="text-muted-foreground text-sm max-w-md mx-auto break-words">
          {#if !redirected}
            {reason === "never"
              ? m.catalogs_never_desc()
              : isAdmin && host
                ? m.catalogs_private_admin({ host })
                : m.catalogs_private_reader()}
          {:else if !host}
            {m.catalogs_redirect_reader()}
          {:else if reason === "never"}
            {m.catalogs_redirect_never({ host })}
          {:else}
            {m.catalogs_redirect_private({ host })}
          {/if}
        </p>
        {#if isAdmin}
          <div class="mt-6 flex flex-wrap justify-center gap-2">
            {#if host && reason !== "never"}
              <!-- A redirect asks for another host than the admin chose:
                   allowing it is not the obvious answer. -->
              <Button
                variant={redirected ? "outline" : "default"}
                class="rounded-xl"
                disabled={allowing}
                onclick={() => allowHost(host)}
              >
                {m.private_network_allow({ host })}
              </Button>
            {/if}
            {#if redirected || reason === "never"}
              <Button
                variant="outline"
                class="rounded-xl"
                onclick={() => goto("/catalogs")}
              >
                {m.catalogs_edit()}
              </Button>
            {/if}
          </div>
        {/if}
      {:else if error === "outside"}
        <Lock class="mx-auto mb-4 text-muted-foreground/30" size={48} />
        <p class="text-muted-foreground text-lg">
          {m.catalogs_outside_error()}
        </p>
      {:else}
        <Rss class="mx-auto mb-4 text-muted-foreground/30" size={48} />
        <p class="text-muted-foreground text-lg mb-6">
          {m.catalogs_feed_error()}
        </p>
        <Button
          variant="outline"
          class="rounded-xl"
          onclick={() => {
            const target = currentFeed() ?? catalog?.url;
            if (target) void loadFeed(target);
          }}
        >
          {m.common_retry()}
        </Button>
      {/if}
    </div>
  {:else}
    <div class="flex items-center justify-between gap-3 mb-6 flex-wrap">
      <h1
        class="text-xl font-bold min-w-0 truncate"
        style="font-family: var(--font-heading)"
      >
        {feedTitle || catalog?.name}
      </h1>
      {#if searchDescUrl}
        <form onsubmit={handleSearch} class="relative w-full sm:w-64">
          <Search
            size={15}
            class="absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground pointer-events-none"
          />
          {#if searchBusy}
            <Loader2
              size={15}
              class="absolute right-3 top-1/2 -translate-y-1/2 text-muted-foreground animate-spin"
            />
          {/if}
          <Input
            bind:value={searchTerms}
            placeholder={m.catalogs_search_placeholder()}
            class="pl-9"
            type="search"
            autocapitalize="none"
            autocorrect="off"
            spellcheck={false}
          />
        </form>
      {/if}
    </div>

    {#if side === "server" && canImport}
      <div class="flex items-center gap-2 mb-6 text-sm text-muted-foreground">
        {#if importLibraries.length > 0}
          <span>{m.catalogs_import_target()}</span>
          <Select.Root
            type="single"
            value={importLibrary ?? undefined}
            onValueChange={(v) => v && pickImportLibrary(v)}
          >
            <Select.Trigger
              class="w-[200px]"
              aria-label={m.catalogs_import_target()}
            >
              {importLibraries.find((l) => l.id === importLibrary)?.name ?? ""}
            </Select.Trigger>
            <Select.Content>
              {#each importLibraries as library (library.id)}
                <Select.Item value={library.id}>{library.name}</Select.Item>
              {/each}
            </Select.Content>
          </Select.Root>
        {:else}
          <span>{m.catalogs_no_upload_library()}</span>
        {/if}
      </div>
    {/if}

    {#if entries.length === 0}
      <div class="flex flex-col items-center justify-center py-24 text-center">
        <div class="mb-4 p-3 bg-primary/10 rounded-xl">
          <Rss class="text-primary/50" size={28} />
        </div>
        <p class="text-muted-foreground text-sm max-w-xs">
          {m.catalogs_feed_empty()}
        </p>
      </div>
    {:else}
      {#if navEntries.length > 0}
        <div class="space-y-2 mb-8">
          {#each navEntries as entry (entry.key)}
            {#if entry.kind === "nav"}
              <a
                href={feedHref(entry.href)}
                class="w-full bg-card card-soft rounded-2xl px-5 py-4 flex items-center gap-3 group"
                style="-webkit-tap-highlight-color: transparent;"
              >
                <div class="flex-1 min-w-0">
                  <h3
                    class="font-medium text-sm truncate text-foreground group-hover:text-primary transition-colors"
                  >
                    {entry.title}
                  </h3>
                  {#if entry.content}
                    <p
                      class="text-muted-foreground text-xs line-clamp-1 mt-0.5"
                    >
                      {entry.content}
                    </p>
                  {/if}
                </div>
                <ChevronRight
                  size={16}
                  class="text-muted-foreground shrink-0"
                />
              </a>
            {/if}
          {/each}
        </div>
      {/if}

      {#if bookEntries.length > 0}
        <div
          class="grid gap-4"
          style="grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));"
        >
          {#each bookEntries as entry (entry.key)}
            {@const coverSrc = coverOf(entry)}
            {@const dl = $catalogItemStates.get(
              catalogItemKey(catalogId, entry.key),
            )}
            <div class="group">
              <!-- Cover -->
              <div class="h-56 sm:h-64 mb-3 flex items-end justify-center">
                <div class="relative inline-flex">
                  {#if coverSrc && side === "server" && !brokenCovers[entry.key]}
                    <img
                      use:authedSrc={coverSrc}
                      onerror={() =>
                        (brokenCovers = { ...brokenCovers, [entry.key]: true })}
                      alt={entry.title}
                      class="max-h-56 sm:max-h-64 w-auto max-w-full rounded-sm book-shadow"
                      loading="lazy"
                    />
                  {:else if coverSrc}
                    <img
                      src={coverSrc}
                      alt={entry.title}
                      class="max-h-56 sm:max-h-64 w-auto max-w-full rounded-sm book-shadow"
                      loading="lazy"
                    />
                  {:else}
                    <div
                      class="h-56 sm:h-64 aspect-[2/3] bg-secondary rounded-sm flex flex-col items-center justify-center gap-2 p-4 book-shadow"
                    >
                      <BookOpen class="text-muted-foreground/30" size={36} />
                      <span
                        class="text-muted-foreground/60 text-xs text-center line-clamp-3"
                        >{entry.title}</span
                      >
                    </div>
                  {/if}

                  <!-- Download overlay -->
                  <!-- Imported (gold check) and already-there (plain book)
                       must not look alike: the card is where the eye is. -->
                  {#if dl?.status === "duplicate"}
                    <svelte:element
                      this={dl.href ? "a" : "span"}
                      href={dl.href ? dl.href : undefined}
                      class="absolute bottom-1.5 right-1.5 bg-card text-foreground border border-border p-1.5 rounded-full"
                      title={side === "server"
                        ? m.catalogs_server_duplicate()
                        : m.catalogs_duplicate()}
                    >
                      <BookCheck size={14} />
                    </svelte:element>
                  {:else if dl?.status === "imported" && dl.href}
                    <a
                      href={dl.href}
                      class="absolute bottom-1.5 right-1.5 bg-primary text-primary-foreground p-1.5 rounded-full"
                      title={m.catalogs_server_imported()}
                    >
                      <Check size={14} />
                    </a>
                  {:else if dl?.status === "imported"}
                    <span
                      class="absolute bottom-1.5 right-1.5 bg-primary text-primary-foreground p-1.5 rounded-full"
                      title={m.catalogs_imported()}
                    >
                      <Check size={14} />
                    </span>
                  {:else if dl?.status === "downloading" || dl?.status === "queued"}
                    <span
                      class="absolute bottom-1.5 right-1.5 flex items-center gap-1 bg-black/60 text-white/90 px-1.5 py-1 rounded-full text-[10px] font-medium"
                      title={side === "device"
                        ? m.catalogs_downloading()
                        : m.catalogs_importing()}
                    >
                      <Loader2 class="animate-spin" size={12} />
                      {#if dl.status === "downloading" && dl.pct !== null}
                        {dl.pct}%
                      {/if}
                    </span>
                  {:else if !canImport || (side === "server" && !importLibrary)}
                    <!-- Browsing only: no upload permission, or nowhere to import. -->
                  {:else if !downloadable(entry)}
                    <span
                      class="absolute bottom-1.5 right-1.5 bg-black/40 text-white/50 p-1.5 rounded-full"
                      title={side === "device"
                        ? m.catalogs_no_epub()
                        : m.catalogs_import_unsupported()}
                    >
                      <Download size={14} />
                    </span>
                  {:else}
                    <button
                      class="absolute bottom-1.5 right-1.5 p-1.5 rounded-full bg-black/60 text-white/90 hover:bg-primary hover:text-primary-foreground transition-all duration-200"
                      style="-webkit-tap-highlight-color: transparent; touch-action: manipulation;"
                      title={side === "device"
                        ? m.catalogs_download()
                        : m.catalogs_import()}
                      onclick={() => requestDownload(entry)}
                    >
                      {#if dl?.status === "error"}
                        <RefreshCw size={14} />
                      {:else}
                        <Download size={14} />
                      {/if}
                    </button>
                  {/if}
                </div>
              </div>

              <!-- Info below cover -->
              <div class="min-h-[3rem]">
                <h3
                  class="font-medium text-sm line-clamp-2 leading-snug text-foreground"
                >
                  {entry.title}
                </h3>
                {#if entry.authors.length}
                  <p class="text-muted-foreground text-xs mt-0.5 line-clamp-1">
                    {entry.authors.join(", ")}
                  </p>
                {/if}
                {#if dl?.status === "imported" || dl?.status === "duplicate"}
                  <!-- The outcome, in words, right under the book tapped. -->
                  {@const outcome =
                    dl.status === "imported"
                      ? side === "server"
                        ? m.catalogs_state_imported()
                        : m.catalogs_imported()
                      : side === "server"
                        ? m.catalogs_state_duplicate()
                        : m.catalogs_duplicate()}
                  <svelte:element
                    this={dl.href ? "a" : "p"}
                    href={dl.href ? dl.href : undefined}
                    class="mt-1 block text-xs font-medium {dl.status ===
                    'imported'
                      ? 'text-primary'
                      : 'text-foreground'} {dl.href ? 'hover:underline' : ''}"
                  >
                    {outcome}
                  </svelte:element>
                {/if}
                {#if variantOf(entry)}
                  <!-- Catalogs list one book per variant (Gutenberg: with
                       and without images); the link's name tells them apart. -->
                  <p
                    class="text-muted-foreground/80 text-xs mt-0.5 line-clamp-2"
                  >
                    {variantOf(entry)}
                  </p>
                {/if}
              </div>
            </div>
          {/each}
        </div>
      {/if}

      {#if nextUrl}
        <div class="mt-8 pb-8 text-center">
          <Button
            variant="outline"
            class="rounded-xl"
            disabled={loadingMore}
            onclick={loadMore}
          >
            {#if loadingMore}
              <Loader2 class="animate-spin" size={16} />
            {/if}
            {m.catalogs_load_more()}
          </Button>
        </div>
      {/if}
    {/if}
  {/if}
</div>
