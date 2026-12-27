<script lang="ts">
  import { formatDate } from "#lib/format.ts";
  import { page } from "$app/state";
  import { onMount } from "svelte";
  import { adminApi } from "#lib/api/admin.ts";
  import { toastStore } from "#lib/stores/toast.ts";
  import { confirmDialog } from "#lib/stores/confirm.ts";
  import type { UserOut, UserLibraryAccess } from "#lib/types.ts";
  import { UserRole } from "#lib/types.ts";
  import {
    Shield,
    User,
    Download,
    Upload,
    KeyRound,
    Trash2,
    TriangleAlert,
  } from "@lucide/svelte";
  import { authStore } from "#lib/stores/auth.ts";
  import BackButton from "#lib/components/BackButton.svelte";
  import LibraryIcon from "#lib/components/LibraryIcon.svelte";
  import { Button } from "#lib/components/ui/button/index.ts";
  import { Input } from "#lib/components/ui/input/index.ts";
  import { Label } from "#lib/components/ui/label/index.ts";
  import * as Dialog from "#lib/components/ui/dialog/index.ts";
  import { goto } from "$app/navigation";
  import * as m from "#lib/paraglide/messages.js";
  import HelpHint from "#lib/components/HelpHint.svelte";

  let userId = $derived(page.params.id as string);
  let user = $state<UserOut | null>(null);
  let allUsers = $state<UserOut[]>([]);
  let libraryAccess = $state<UserLibraryAccess[]>([]);
  let loading = $state(true);

  // Reset password dialog
  let showResetDialog = $state(false);
  let resetPassword = $state("");
  let resetting = $state(false);

  onMount(async () => {
    await loadData();
  });

  async function loadData() {
    loading = true;
    try {
      const [users, access] = await Promise.all([
        adminApi.getUsers(),
        adminApi.getLibraryAccess(userId),
      ]);
      allUsers = users;
      user = users.find((u) => u.id === userId) ?? null;
      libraryAccess = access;
    } catch (e) {
      toastStore.error((e as Error).message);
    } finally {
      loading = false;
    }
  }

  async function toggleDownload() {
    if (!user) return;
    try {
      const updated = await adminApi.updatePermissions(userId, {
        can_download: !user.can_download,
      });
      user = updated;
      toastStore.success(
        `Download ${updated.can_download ? "enabled" : "disabled"} for ${user.username}`,
      );
    } catch (e) {
      toastStore.error((e as Error).message);
    }
  }

  async function toggleUpload() {
    if (!user) return;
    try {
      const updated = await adminApi.updatePermissions(userId, {
        can_upload: !user.can_upload,
      });
      user = updated;
      toastStore.success(
        `Upload ${updated.can_upload ? "enabled" : "disabled"} for ${user.username}`,
      );
    } catch (e) {
      toastStore.error((e as Error).message);
    }
  }

  // One change at a time: each reads what the one before it wrote.
  let lastChange: Promise<unknown> = Promise.resolve();
  function setExcluded(libraryIds: string[], excluded: boolean) {
    const change = lastChange.then(async () => {
      libraryAccess = await adminApi.setLibraryAccess(
        userId,
        libraryIds,
        excluded,
      );
    });
    lastChange = change.catch(() => {});
    return change;
  }

  async function toggleLibraryExclusion(libraryId: string) {
    const current = libraryAccess.find((a) => a.library_id === libraryId);
    if (!current) return;

    try {
      await setExcluded([libraryId], !current.excluded);
      toastStore.success(
        `${current.excluded ? "Granted" : "Revoked"} access to ${current.library_name}`,
      );
    } catch (e) {
      toastStore.error((e as Error).message);
    }
  }

  async function setAllLibraryAccess(grantAll: boolean) {
    try {
      await setExcluded(
        libraryAccess.map((a) => a.library_id),
        !grantAll,
      );
      toastStore.success(
        grantAll ? "Granted all library access" : "Revoked all library access",
      );
    } catch (e) {
      toastStore.error((e as Error).message);
    }
  }

  async function toggleRole() {
    if (!user) return;
    const newRole =
      user.role === UserRole.Admin ? UserRole.User : UserRole.Admin;
    try {
      await adminApi.updateRole(userId, newRole);
      user = { ...user, role: newRole };
      toastStore.success(`Updated role for ${user.username}`);
    } catch (e) {
      toastStore.error((e as Error).message);
    }
  }

  async function handleResetPassword() {
    if (!user || !resetPassword) return;
    if (resetPassword.length < 8) {
      toastStore.error(m.auth_password_too_short());
      return;
    }
    resetting = true;
    try {
      await adminApi.resetPassword(userId, resetPassword);
      toastStore.success(`Password reset for ${user.username}`);
      showResetDialog = false;
      resetPassword = "";
    } catch (e) {
      toastStore.error((e as Error).message);
    } finally {
      resetting = false;
    }
  }

  async function handleDelete() {
    if (!user) return;
    if (
      !(await confirmDialog({
        title: m.admin_users_delete_confirm({ username: user.username }),
        destructive: true,
      }))
    )
      return;
    try {
      await adminApi.deleteUser(userId);
      toastStore.success(`Deleted user ${user.username}`);
      goto("/admin/users");
    } catch (e) {
      toastStore.error((e as Error).message);
    }
  }

  let isAdmin = $derived(user?.role === UserRole.Admin);
  let isSelf = $derived(user?.id === $authStore.user?.id);
  let isLastAdmin = $derived(
    isAdmin && allUsers.filter((u) => u.role === UserRole.Admin).length <= 1,
  );
  let cannotDelete = $derived(isSelf);
  let allGranted = $derived(libraryAccess.every((a) => !a.excluded));
  let allExcluded = $derived(libraryAccess.every((a) => a.excluded));
</script>

<svelte:head>
  <title>{user?.username ?? m.admin_users_heading()} - Admin - BeePub</title>
</svelte:head>

<div class="max-w-5xl mx-auto px-4 sm:px-8 py-6">
  <div class="mb-1">
    <BackButton href="/admin/users" label={m.admin_users_heading()} />
  </div>

  {#if loading}
    <div class="animate-pulse space-y-4 mt-6">
      <div class="h-8 bg-secondary/50 rounded w-48"></div>
      <div class="h-4 bg-secondary/30 rounded w-32"></div>
      <div class="h-32 bg-secondary/20 rounded-2xl"></div>
    </div>
  {:else if !user}
    <p class="text-muted-foreground mt-6">{m.admin_user_not_found()}</p>
  {:else}
    <!-- Header -->
    <div class="flex items-center justify-between mt-4 mb-8">
      <div>
        <h1 class="text-3xl font-bold text-foreground">{user.username}</h1>
        <div class="flex items-center gap-3 mt-2">
          <span
            class="inline-flex items-center gap-1 text-xs px-2.5 py-1 rounded-full font-medium {isAdmin
              ? 'bg-primary/10 text-primary'
              : 'bg-secondary text-muted-foreground'}"
          >
            {#if isAdmin}
              <Shield size={10} />
            {:else}
              <User size={10} />
            {/if}
            {user.role}
          </span>
          <span class="text-sm text-muted-foreground">
            Joined {formatDate(user.created_at, "numeric")}
          </span>
        </div>
      </div>
    </div>

    {#if isLastAdmin}
      <div
        class="flex items-center gap-2 px-4 py-3 mb-6 rounded-xl bg-amber-500/10 text-amber-700 text-sm"
      >
        <TriangleAlert size={16} class="shrink-0" />
        {m.admin_user_last_admin()}
      </div>
    {/if}

    <!-- Actions -->
    <div class="flex items-center gap-3 flex-wrap mb-6">
      <Button
        variant="outline"
        class="rounded-xl bg-card"
        onclick={toggleRole}
        disabled={isLastAdmin}
      >
        <Shield size={14} />
        {isAdmin ? m.admin_user_demote() : m.admin_user_promote()}
      </Button>
      <Button
        variant="outline"
        class="rounded-xl bg-card"
        onclick={() => {
          resetPassword = "";
          showResetDialog = true;
        }}
      >
        <KeyRound size={14} />
        {m.admin_user_reset_password()}
      </Button>
    </div>

    <!-- Permissions -->
    {#if isAdmin}
      <div class="bg-card card-soft rounded-2xl p-5 mb-6">
        <div class="flex items-center gap-2 text-muted-foreground">
          <Shield size={16} />
          <span class="text-sm">{m.admin_user_admin_info()}</span>
        </div>
      </div>
    {:else}
      <!-- Download Permission -->
      <div class="bg-card card-soft rounded-2xl p-5 mb-6">
        <h2 class="text-lg font-semibold text-foreground mb-4">
          {m.admin_user_permissions()}
        </h2>
        <div class="flex items-center justify-between gap-4">
          <div class="flex items-center gap-3 min-w-0">
            <Download size={18} class="text-muted-foreground shrink-0" />
            <div class="min-w-0">
              <div class="flex items-center gap-1.5">
                <p class="text-sm font-medium text-foreground">
                  {m.admin_user_download_label()}
                </p>
                <HelpHint
                  about={m.admin_user_download_label()}
                  text={m.admin_user_download_help()}
                />
              </div>
            </div>
          </div>
          <button
            class="relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors {user.can_download
              ? 'bg-primary'
              : 'bg-secondary'}"
            onclick={toggleDownload}
            aria-label={m.admin_user_download_label()}
          >
            <span
              class="inline-block h-4 w-4 transform rounded-full bg-white transition-transform {user.can_download
                ? 'translate-x-6'
                : 'translate-x-1'}"
            ></span>
          </button>
        </div>
        {#if !user.can_download}
          <div
            class="mt-3 flex items-start gap-2 rounded-lg bg-amber-500/10 px-3 py-2 text-xs text-amber-600 dark:text-amber-400"
          >
            <TriangleAlert size={14} class="mt-0.5 shrink-0" />
            <span>{m.admin_user_download_off_warning()}</span>
          </div>
        {/if}
        <div class="flex items-center justify-between gap-4 mt-4">
          <div class="flex items-center gap-3 min-w-0">
            <Upload size={18} class="text-muted-foreground shrink-0" />
            <div class="min-w-0">
              <p class="text-sm font-medium text-foreground">
                {m.admin_user_upload_label()}
              </p>
              <p class="text-xs text-muted-foreground">
                {m.admin_user_upload_help()}
              </p>
            </div>
          </div>
          <button
            class="relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors {user.can_upload
              ? 'bg-primary'
              : 'bg-secondary'}"
            onclick={toggleUpload}
            aria-label={m.admin_user_upload_label()}
          >
            <span
              class="inline-block h-4 w-4 transform rounded-full bg-white transition-transform {user.can_upload
                ? 'translate-x-6'
                : 'translate-x-1'}"
            ></span>
          </button>
        </div>
      </div>

      <!-- Library Access -->
      <div class="bg-card card-soft rounded-2xl p-5 mb-6">
        <div class="flex items-center justify-between gap-3 mb-4">
          <h2 class="text-lg font-semibold text-foreground shrink-0">
            {m.admin_user_library_access()}
          </h2>
          {#if libraryAccess.length > 1}
            <div class="flex items-center gap-1.5">
              <button
                class="text-xs px-2 py-1 rounded-lg bg-secondary hover:bg-secondary/80 text-foreground font-medium transition-colors disabled:opacity-40 whitespace-nowrap"
                onclick={() => setAllLibraryAccess(true)}
                disabled={allGranted}
              >
                {m.admin_user_select_all()}
              </button>
              <button
                class="text-xs px-2 py-1 rounded-lg bg-secondary hover:bg-secondary/80 text-foreground font-medium transition-colors disabled:opacity-40 whitespace-nowrap"
                onclick={() => setAllLibraryAccess(false)}
                disabled={allExcluded}
              >
                {m.admin_user_deselect_all()}
              </button>
            </div>
          {/if}
        </div>
        {#if libraryAccess.length === 0}
          <p class="text-sm text-muted-foreground">
            {m.admin_user_no_libraries()}
          </p>
        {:else}
          <div class="space-y-3">
            {#each libraryAccess as lib}
              <div class="flex items-center justify-between gap-4">
                <div class="flex items-center gap-3 min-w-0">
                  <LibraryIcon
                    closed={!lib.open_to_new_users}
                    size={18}
                    class="text-muted-foreground"
                  />
                  <span class="text-sm font-medium text-foreground truncate"
                    >{lib.library_name}</span
                  >
                </div>
                <button
                  class="relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors {!lib.excluded
                    ? 'bg-primary'
                    : 'bg-secondary'}"
                  onclick={() => toggleLibraryExclusion(lib.library_id)}
                  aria-label="Toggle access to {lib.library_name}"
                >
                  <span
                    class="inline-block h-4 w-4 transform rounded-full bg-white transition-transform {!lib.excluded
                      ? 'translate-x-6'
                      : 'translate-x-1'}"
                  ></span>
                </button>
              </div>
            {/each}
          </div>
        {/if}
      </div>
    {/if}

    <!-- Danger Zone -->
    <h2 class="text-sm font-semibold text-destructive mb-2 ml-1">
      {m.admin_user_danger_zone()}
    </h2>
    <div class="border border-destructive/30 rounded-2xl p-5">
      <div class="flex items-center justify-between gap-4">
        <div class="min-w-0">
          <p class="text-sm font-medium text-foreground">
            {m.admin_user_delete()}
          </p>
          <p class="text-xs text-muted-foreground">
            {m.admin_user_delete_help()}
          </p>
        </div>
        <Button
          variant="outline"
          class="rounded-xl border-destructive/30 text-destructive hover:bg-destructive hover:text-white shrink-0"
          onclick={handleDelete}
          disabled={cannotDelete}
        >
          <Trash2 size={14} />
          Delete
        </Button>
      </div>
    </div>
  {/if}
</div>

<!-- Reset Password Dialog -->
<Dialog.Root bind:open={showResetDialog}>
  <Dialog.Content class="sm:max-w-md bg-popover">
    <Dialog.Header>
      <Dialog.Title>{m.admin_user_reset_title()}</Dialog.Title>
      <Dialog.Description class="space-y-2">
        <span class="block">
          {m.admin_user_reset_desc({ username: user?.username ?? "" })}
        </span>
        <span class="block">{m.admin_user_reset_effects()}</span>
      </Dialog.Description>
    </Dialog.Header>
    <form
      onsubmit={(e) => {
        e.preventDefault();
        handleResetPassword();
      }}
      class="space-y-4"
    >
      <div class="space-y-1.5">
        <Label for="reset-password">{m.admin_user_new_password()}</Label>
        <Input
          id="reset-password"
          type="password"
          bind:value={resetPassword}
          placeholder={m.admin_user_new_password_placeholder()}
          required
        />
      </div>
      <Dialog.Footer>
        <Button
          variant="outline"
          class="rounded-xl"
          onclick={() => (showResetDialog = false)}>{m.common_cancel()}</Button
        >
        <Button type="submit" disabled={resetting} class="rounded-xl">
          {resetting ? m.admin_user_resetting() : m.admin_user_reset_password()}
        </Button>
      </Dialog.Footer>
    </form>
  </Dialog.Content>
</Dialog.Root>
