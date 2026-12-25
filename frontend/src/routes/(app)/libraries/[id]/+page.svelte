<script lang="ts">
  import { tick, untrack } from "svelte";
  import { page } from "$app/state";
  import { goto, afterNavigate } from "$app/navigation";
  import { isNative } from "#lib/platform.ts";
  import { authStore } from "#lib/stores/auth.ts";
  import { librariesApi } from "#lib/api/libraries.ts";
  import { booksApi } from "#lib/api/books.ts";
  import { UPLOAD_FORMATS } from "#lib/bookFormats.ts";
  import { libraryUploaded, uploadFiles } from "#lib/services/uploadQueue.ts";
  import { toastStore } from "#lib/stores/toast.ts";
  import { setActiveLibrary } from "#lib/stores/activeLibrary.ts";
  import BookBrowser from "#lib/components/BookBrowser.svelte";
  import type { BookBrowserState } from "#lib/components/BookBrowser.svelte";
  import Modal from "#lib/components/Modal.svelte";
  import Spinner from "#lib/components/Spinner.svelte";
  import { LibraryDetailSkeleton } from "#lib/components/skeletons/index.ts";
  import * as DropdownMenu from "#lib/components/ui/dropdown-menu/index.ts";
  import type { LibraryOut } from "#lib/types.ts";
  import { UserRole } from "#lib/types.ts";
  import {
    ArrowLeftRight,
    BookCopy,
    HardDriveUpload,
    Plus,
    Upload,
    X,
  } from "@lucide/svelte";
  import LocalUploadModal from "#lib/components/LocalUploadModal.svelte";
  import { Button } from "#lib/components/ui/button/index.ts";
  import * as m from "#lib/paraglide/messages.js";
  import type { Snapshot } from "./$types";

  // The "all" pseudo-library spans every accessible library.
  const ALL = "all";

  let id = $derived(page.params.id as string);
  // The address as it stands: a search typed here is written to it without
  // navigating, and `page.url` stays what the page was opened with.
  let query = $derived((page.shallow?.url ?? page.url).searchParams);
  // null while loading a concrete library, and always null for "all".
  let library = $state<LibraryOut | null>(null);
  let loading = $state(true);
  // Bumped after an upload to force the browser to reload the current view.
  let reloadNonce = $state(0);

  let isAdmin = $derived($authStore.user?.role === UserRole.Admin);
  let isCalibre = $derived(!!library?.calibre_path);
  let canUpload = $derived(
    (isAdmin || !!$authStore.user?.can_upload) && !!library && !isCalibre,
  );
  let heading = $derived(library?.name ?? m.allbooks_heading());

  let bookBrowser = $state<BookBrowser>();
  // The desktop table: the page fills the screen and stops scrolling; the
  // table and its panel scroll inside it.
  let pane = $state(false);
  // Before the list is up: whether it will be the table (BookBrowser keeps
  // the choice under the same key; phones always get the grid).
  const opensAsTable =
    typeof window !== "undefined" &&
    window.matchMedia("(min-width: 768px)").matches &&
    (() => {
      try {
        return localStorage.getItem("library-view") === "table";
      } catch {
        return false;
      }
    })();
  let restoreData = $state<BookBrowserState | null>(null);
  // A snapshot was put back for the visit under way.
  let restored = false;

  let fileInput: HTMLInputElement;
  let showUploadModal = $state(false);
  let showLocalUpload = $state(false);
  let dragOver = $state(false);

  interface PageSnapshot {
    // None when the page was left before its list was up.
    browserState: BookBrowserState | null;
    library: LibraryOut | null;
    scrollY: number;
  }

  export const snapshot: Snapshot<PageSnapshot> = {
    capture: () => ({
      browserState: bookBrowser?.isLoaded() ? bookBrowser.getState() : null,
      library,
      scrollY: window.scrollY,
    }),
    restore: (data) => {
      if (data.browserState) void putBack(data, data.browserState);
    },
  };

  async function putBack(data: PageSnapshot, state: BookBrowserState) {
    restored = true;
    library = data.library;
    setActiveLibrary(id);
    restoreData = state;
    // The browser reads the state only when it is created; one may be up
    // already (Back within the same library).
    reloadNonce += 1;
    loading = false;
    await tick();
    await tick();
    window.scrollTo(0, data.scrollY);
    // Only now may the list's edges load on scroll.
    bookBrowser?.scrollRestored();
    restoreData = null;
  }

  // Also runs on same-route navigation (library A -> library B), which does
  // NOT remount this component — every bit of per-library state resets here.
  afterNavigate(async (nav) => {
    if (nav.shallow && nav.type === "goto") return;

    // The same library, reached again without leaving it (the global
    // search's Enter sends its query here; Back returns from that): the
    // browser reads its query only when it is created, so it is created
    // again.
    const sameLibrary =
      !!bookBrowser &&
      nav.from?.route.id === nav.to?.route.id &&
      nav.from?.params?.id === nav.to?.params?.id;
    // On Back and on a reload the snapshot is handed over just after this
    // runs (in the app, a reload does it just before). Starting here at
    // once would put up a list that never sees it.
    if (nav.type === "popstate" || nav.type === "enter")
      await new Promise((resolve) => setTimeout(resolve));
    if (restored) {
      restored = false;
      return;
    }
    restoreData = null;
    const asked = (nav.to?.url.searchParams.get("search") ?? "").trim();
    if (sameLibrary && asked !== bookBrowser?.getState().searchQuery.trim())
      reloadNonce += 1;
    library = null;
    if (id === ALL) {
      setActiveLibrary(ALL);
      loading = false;
      return;
    }
    loading = true;
    try {
      library = await librariesApi.get(id);
    } catch (e) {
      toastStore.error((e as Error).message);
      // Don't leave the active library pointing at a dead id — the nav
      // entry would bounce through this error on every tap.
      setActiveLibrary(ALL);
      goto("/libraries", { replace: true });
      return;
    }
    setActiveLibrary(id);
    loading = false;
  });

  // The library both lists are asked for — none for the "all" pseudo-library.
  let scope = $derived(id === ALL ? undefined : id);

  function fetchBooks(params: {
    search?: string;
    author?: string;
    tag?: string;
    series?: string;
    format?: string;
    sort?: string;
    order?: string;
    limit?: number;
    offset?: number;
  }) {
    return booksApi.getAll({ ...params, library: scope });
  }

  function fetchGrouped(params: {
    search?: string;
    author?: string;
    tag?: string;
    sort?: string;
    order?: string;
    limit?: number;
    offset?: number;
  }) {
    return booksApi.getGrouped({ ...params, library: scope });
  }

  function handleStateChange(state: BookBrowserState) {
    const url = new URL(page.url.href);

    if (state.searchQuery) url.searchParams.set("search", state.searchQuery);
    else url.searchParams.delete("search");
    if (state.filterAuthor) url.searchParams.set("author", state.filterAuthor);
    else url.searchParams.delete("author");
    if (state.filterTag) url.searchParams.set("tag", state.filterTag);
    else url.searchParams.delete("tag");
    if (state.filterSeries) url.searchParams.set("series", state.filterSeries);
    else url.searchParams.delete("series");
    if (state.filterFormat) url.searchParams.set("format", state.filterFormat);
    else url.searchParams.delete("format");
    if (state.sortValue !== "added_at:desc")
      url.searchParams.set("sort", state.sortValue);
    else url.searchParams.delete("sort");
    if (state.collapse) url.searchParams.set("collapse", "1");
    else url.searchParams.delete("collapse");

    goto(url, { shallow: true, replace: true });
  }

  // Two-step upload: files are listed first (a chance to catch a wrong
  // file, and to see the options that apply to them), then sent together.
  let pendingFiles = $state<File[]>([]);
  function openUploadModal() {
    showUploadModal = true;
  }
  function closeUploadModal() {
    showUploadModal = false;
    pendingFiles = [];
  }

  function addFiles(files: FileList | null) {
    if (!files) return;
    for (const file of Array.from(files)) {
      const dup = pendingFiles.some(
        (p) => p.name === file.name && p.size === file.size,
      );
      if (!dup) pendingFiles.push(file);
    }
  }

  function fmtSize(bytes: number): string {
    if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
    return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  }

  // Sent in the background: the transfer panel reports each file, and the
  // grid reloads when the batch lands (libraryUploaded, below).
  function uploadPending() {
    if (pendingFiles.length === 0 || id === ALL) return;
    uploadFiles([...pendingFiles], id);
    pendingFiles = [];
    showUploadModal = false;
  }

  // Uploads finishing into the library on screen refresh it (only ones
  // that land while it's up — an old signal must not reload a page just
  // restored from its snapshot).
  const shownAt = Date.now();
  $effect(() => {
    const landed = $libraryUploaded;

    if (landed && landed.libraryId === id && landed.at > shownAt)
      untrack(() => (reloadNonce += 1));
  });

  // A drop anywhere on the page lands in the dialog, not straight on the
  // server.
  function onDrop(e: DragEvent) {
    e.preventDefault();
    dragOver = false;
    if (id === ALL) return;
    addFiles(e.dataTransfer?.files ?? null);
    openUploadModal();
  }
</script>

<svelte:head>
  <title>{m.library_page_title({ name: heading })}</title>
</svelte:head>

<div
  class="px-6 sm:px-8 py-6 {pane && !loading
    ? 'md:h-[calc(100dvh-env(safe-area-inset-top,0px))] md:flex md:flex-col md:overflow-hidden'
    : ''}"
>
  {#if loading}
    <LibraryDetailSkeleton table={opensAsTable} />
  {:else}
    <div
      class="flex flex-col sm:flex-row sm:items-center justify-between gap-3 mb-6 shrink-0"
    >
      <div class="min-w-0">
        <!-- Calibre-style: the library name IS the switcher — tapping it
             goes up to the cards page to pick another library. -->
        <a
          href="/libraries"
          class="group inline-flex items-center gap-2 max-w-full"
          title={m.library_switch()}
          aria-label={m.library_switch()}
        >
          <h1
            class="text-2xl font-bold text-foreground truncate group-hover:text-primary transition-colors"
          >
            {heading}
          </h1>
          <ArrowLeftRight
            size={18}
            class="shrink-0 text-muted-foreground/60 group-hover:text-primary transition-colors"
          />
        </a>
        {#if library?.description}
          <p class="text-muted-foreground text-sm mt-1">
            {library.description}
          </p>
        {/if}
      </div>
      {#if canUpload}
        <DropdownMenu.Root>
          <DropdownMenu.Trigger>
            <button
              class="shrink-0 flex items-center gap-2 bg-primary hover:bg-primary/90 text-primary-foreground font-medium px-4 py-2 rounded-xl transition-colors"
            >
              <Plus size={16} />
              {m.library_add_books()}
            </button>
          </DropdownMenu.Trigger>
          <DropdownMenu.Content align="end">
            <DropdownMenu.Item onclick={openUploadModal}>
              <Upload size={14} />
              {m.library_upload()}
            </DropdownMenu.Item>
            {#if isNative()}
              <DropdownMenu.Item onclick={() => (showLocalUpload = true)}>
                <HardDriveUpload size={14} />
                {m.local_upload_source()}
              </DropdownMenu.Item>
            {/if}
            <DropdownMenu.Item
              onclick={() => goto(`/libraries/${id}/physical/new`)}
            >
              <BookCopy size={14} />
              {m.physical_add()}
            </DropdownMenu.Item>
          </DropdownMenu.Content>
        </DropdownMenu.Root>
      {/if}
    </div>

    <!-- svelte-ignore a11y_no_static_element_interactions -->
    <div
      ondragover={canUpload
        ? (e) => {
            e.preventDefault();
            dragOver = true;
          }
        : undefined}
      ondragleave={canUpload ? () => (dragOver = false) : undefined}
      ondrop={canUpload ? onDrop : undefined}
      class="{dragOver ? 'ring-2 ring-primary/30 rounded-2xl' : ''} {pane
        ? 'md:flex-1 md:min-h-0 md:flex md:flex-col'
        : ''}"
    >
      {#key `${id}:${reloadNonce}`}
        <BookBrowser
          bind:this={bookBrowser}
          {fetchBooks}
          {fetchGrouped}
          collapsible
          {restoreData}
          initialSearch={(query.get("search") ?? "").trim()}
          initialTag={(query.get("tag") ?? "").trim()}
          initialAuthor={(query.get("author") ?? "").trim()}
          initialSeries={(query.get("series") ?? "").trim()}
          initialFormat={(query.get("format") ?? "").trim()}
          initialSort={query.get("sort") || "added_at:desc"}
          initialCollapse={query.get("collapse") === "1"}
          emptyMessage={m.browser_library_empty()}
          searchPlaceholder={library
            ? m.browser_search_in_library({ name: library.name })
            : m.browser_search_all()}
          onStateChange={handleStateChange}
          onpane={(on) => (pane = on)}
          library={scope}
          searchEverywhereHref={scope
            ? (q) => `/libraries/all?search=${encodeURIComponent(q)}`
            : undefined}
        />
      {/key}
    </div>
  {/if}
</div>

<Modal
  title={m.library_upload()}
  open={showUploadModal}
  onclose={closeUploadModal}
>
  <div class="space-y-4">
    <div
      class="border-2 border-dashed border-border rounded-2xl text-center cursor-pointer hover:border-primary/50 hover:bg-primary/5 transition-colors {pendingFiles.length
        ? 'p-5'
        : 'p-10'}"
      onclick={() => fileInput?.click()}
      ondragover={(e) => e.preventDefault()}
      ondrop={(e) => {
        e.preventDefault();
        addFiles(e.dataTransfer?.files ?? null);
      }}
      role="button"
      tabindex="0"
      onkeydown={(e) => e.key === "Enter" && fileInput?.click()}
    >
      <Upload
        class="mx-auto text-muted-foreground/40 mb-3"
        size={pendingFiles.length ? 24 : 36}
      />
      <p class="text-foreground font-medium">{m.library_upload_drag()}</p>
      <p class="text-muted-foreground text-sm mt-1">
        {m.library_upload_hint()}
      </p>
      <input
        bind:this={fileInput}
        type="file"
        accept={UPLOAD_FORMATS.map((format) => `.${format}`).join(",")}
        multiple
        class="hidden"
        onchange={(e) => {
          addFiles(e.currentTarget.files);
          e.currentTarget.value = "";
        }}
      />
    </div>
    {#if pendingFiles.length}
      <ul class="divide-y divide-border rounded-xl border border-border">
        {#each pendingFiles as file, i (file.name + file.size)}
          <li class="flex items-center gap-3 px-3 py-2 text-sm">
            <span class="flex-1 truncate" title={file.name}>{file.name}</span>
            <span class="text-muted-foreground tabular-nums shrink-0"
              >{fmtSize(file.size)}</span
            >
            <button
              type="button"
              class="text-muted-foreground hover:text-foreground disabled:opacity-40 shrink-0"
              aria-label={m.library_upload_remove({ name: file.name })}
              onclick={() => pendingFiles.splice(i, 1)}
            >
              <X size={16} />
            </button>
          </li>
        {/each}
      </ul>
    {/if}
    <div class="flex items-center justify-end gap-3">
      <Button
        class="rounded-xl"
        disabled={pendingFiles.length === 0}
        onclick={uploadPending}
      >
        {m.library_upload_confirm({ count: String(pendingFiles.length) })}
      </Button>
    </div>
  </div>
</Modal>

{#if library}
  <LocalUploadModal
    open={showLocalUpload}
    libraryId={library.id}
    onclose={() => (showLocalUpload = false)}
  />
{/if}
