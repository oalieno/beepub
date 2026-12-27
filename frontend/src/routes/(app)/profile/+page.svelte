<script lang="ts">
  import { onMount } from "svelte";
  import { goto } from "$app/navigation";
  import { authStore } from "#lib/stores/auth.ts";
  import { authApi } from "#lib/api/auth.ts";
  import { get } from "#lib/api/client.ts";
  import { tokensApi } from "#lib/api/tokens.ts";
  import { toastStore } from "#lib/stores/toast.ts";
  import { UserRole, type ApiToken } from "#lib/types.ts";
  import {
    BookOpen,
    Highlighter,
    Settings,
    Rss,
    Dices,
    LogOut,
    ChevronRight,
    KeyRound,
    UserRound,
    Eye,
    EyeOff,
  } from "@lucide/svelte";
  import * as Avatar from "#lib/components/ui/avatar/index.ts";
  import { Checkbox } from "#lib/components/ui/checkbox/index.ts";
  import { Input } from "#lib/components/ui/input/index.ts";
  import { Label } from "#lib/components/ui/label/index.ts";
  import { Button } from "#lib/components/ui/button/index.ts";
  import * as m from "#lib/paraglide/messages.js";
  import LanguageSection from "#lib/components/settings/LanguageSection.svelte";
  import AboutSection from "#lib/components/settings/AboutSection.svelte";
  import AppearanceSection from "#lib/components/settings/AppearanceSection.svelte";
  import ApiTokensSection from "#lib/components/settings/ApiTokensSection.svelte";
  import EReaderSection from "#lib/components/settings/EReaderSection.svelte";

  let isAdmin = $derived($authStore.user?.role === UserRole.Admin);

  let appVersion = $state("");
  onMount(async () => {
    try {
      const health = (await get("/health")) as { version?: string };
      const v = health.version ?? "";
      appVersion = /^\d/.test(v) ? `v${v}` : v;
    } catch {
      // version display is cosmetic; ignore failures (e.g. offline)
    }
  });

  // Account settings
  let showChangeUsername = $state(false);
  let newUsername = $state($authStore.user?.username ?? "");
  let changingUsername = $state(false);
  let usernameError = $state("");

  let showChangePassword = $state(false);
  let currentPassword = $state("");
  let newPassword = $state("");
  let confirmPassword = $state("");
  let changingPassword = $state(false);
  let showCurrentPw = $state(false);
  let showNewPw = $state(false);
  let passwordError = $state("");

  // Null until asked for: by the section that lists them, or by the form
  // that offers to revoke them.
  let apiTokens = $state<ApiToken[] | null>(null);
  let revokeApiTokens = $state(true);

  async function loadApiTokens() {
    apiTokens = await tokensApi.list();
  }

  async function toggleChangePassword() {
    showChangePassword = !showChangePassword;
    passwordError = "";
    revokeApiTokens = true;
    if (!showChangePassword) return;
    try {
      await loadApiTokens();
    } catch (e) {
      passwordError = (e as Error).message;
    }
  }

  async function logout() {
    await authStore.logout();
    goto("/login");
  }

  async function handleChangePassword() {
    passwordError = "";
    if (newPassword !== confirmPassword) {
      passwordError = m.profile_password_mismatch();
      return;
    }
    if (newPassword.length < 8) {
      passwordError = m.auth_password_too_short();
      return;
    }
    changingPassword = true;
    try {
      await authStore.changePassword(
        $authStore.user?.username ?? "",
        currentPassword,
        newPassword,
        { revokeApiTokens },
      );
      toastStore.success(m.profile_password_changed());
      // (Asked again, rather than taken as done.)
      if (apiTokens?.length) void loadApiTokens().catch(() => {});
      showChangePassword = false;
      currentPassword = "";
      newPassword = "";
      confirmPassword = "";
    } catch (e) {
      passwordError = (e as Error).message;
    } finally {
      changingPassword = false;
    }
  }

  async function handleChangeUsername() {
    usernameError = "";
    const trimmedUsername = newUsername.trim();
    if (!trimmedUsername) {
      usernameError = m.profile_username_required();
      return;
    }

    changingUsername = true;
    try {
      const user = await authApi.updateUsername(trimmedUsername);
      authStore.setUser(user);
      newUsername = user.username;
      toastStore.success(m.profile_username_changed());
      showChangeUsername = false;
    } catch (e) {
      usernameError = (e as Error).message;
    } finally {
      changingUsername = false;
    }
  }

  interface ProfileLink {
    href: string;
    label: string;
    icon: typeof BookOpen;
  }

  // No online gating: offline swaps the whole app for the offline shell,
  // which never renders this page.
  let mobileLinks = $derived<ProfileLink[]>([
    {
      href: "/highlights",
      label: m.nav_highlights(),
      icon: Highlighter,
    },
    // The server library's catalogs (the sidebar has them on wide screens).
    { href: "/catalogs", label: m.nav_catalogs(), icon: Rss },
    { href: "/gacha", label: m.nav_gacha(), icon: Dices },
    ...(isAdmin
      ? [
          {
            href: "/admin",
            label: m.nav_admin(),
            icon: Settings,
          } satisfies ProfileLink,
        ]
      : []),
  ]);
</script>

<div class="max-w-5xl mx-auto px-6 sm:px-8 py-8">
  <!-- User info -->
  <div class="flex flex-col items-center gap-3 mb-8">
    <Avatar.Root class="h-20 w-20">
      <Avatar.Fallback
        class="bg-primary text-primary-foreground text-2xl font-semibold"
      >
        {$authStore.user?.username?.charAt(0).toUpperCase() ?? "?"}
      </Avatar.Fallback>
    </Avatar.Root>
    <div class="text-center">
      <h1 class="text-xl font-bold" style="font-family: var(--font-heading)">
        {$authStore.user?.username}
      </h1>
    </div>
  </div>

  <!-- Language & account settings -->
  <div class="bg-card card-soft rounded-2xl overflow-hidden mb-4">
    <LanguageSection />

    <!-- Divider -->
    <div class="flex justify-center">
      <div class="w-4/5 h-px bg-border" style="transform: scaleY(0.5);"></div>
    </div>

    <AppearanceSection />

    <!-- Divider -->
    <div class="flex justify-center">
      <div class="w-4/5 h-px bg-border" style="transform: scaleY(0.5);"></div>
    </div>

    <EReaderSection />

    <!-- Username/password changes are blocked server-side for the shared
         demo account, so don't offer them. -->
    {#if !$authStore.user?.is_demo}
      <!-- Divider -->
      <div class="flex justify-center">
        <div class="w-4/5 h-px bg-border" style="transform: scaleY(0.5);"></div>
      </div>

      <!-- Change Username -->
      <button
        class="flex items-center gap-3 px-4 py-3.5 w-full text-left hover:bg-secondary/50 transition-colors"
        onclick={() => {
          showChangeUsername = !showChangeUsername;
          newUsername = $authStore.user?.username ?? "";
          usernameError = "";
        }}
      >
        <UserRound size={20} class="text-muted-foreground shrink-0" />
        <span class="text-sm font-medium flex-1"
          >{m.profile_change_username()}</span
        >
        <ChevronRight
          size={16}
          class="text-muted-foreground/50 transition-transform {showChangeUsername
            ? 'rotate-90'
            : ''}"
        />
      </button>
      {#if showChangeUsername}
        <form
          onsubmit={(e) => {
            e.preventDefault();
            handleChangeUsername();
          }}
          class="px-4 py-4 space-y-3"
        >
          <div class="space-y-1.5">
            <Label for="new-username" class="text-sm"
              >{m.profile_new_username()}</Label
            >
            <Input
              id="new-username"
              bind:value={newUsername}
              placeholder={m.profile_new_username_placeholder()}
              autocapitalize="none"
              autocomplete="username"
              autocorrect="off"
              spellcheck={false}
              inputmode="text"
              maxlength={50}
              required
            />
          </div>
          {#if usernameError}
            <p class="text-sm text-red-600">{usernameError}</p>
          {/if}
          <Button
            type="submit"
            disabled={changingUsername}
            class="rounded-xl text-sm"
          >
            {changingUsername
              ? m.profile_saving()
              : m.profile_change_username()}
          </Button>
        </form>
      {/if}

      <!-- Divider -->
      <div class="flex justify-center">
        <div class="w-4/5 h-px bg-border" style="transform: scaleY(0.5);"></div>
      </div>

      <!-- Change Password -->
      <button
        class="flex items-center gap-3 px-4 py-3.5 w-full text-left hover:bg-secondary/50 transition-colors"
        onclick={toggleChangePassword}
      >
        <KeyRound size={20} class="text-muted-foreground shrink-0" />
        <span class="text-sm font-medium flex-1"
          >{m.profile_change_password()}</span
        >
        <ChevronRight
          size={16}
          class="text-muted-foreground/50 transition-transform {showChangePassword
            ? 'rotate-90'
            : ''}"
        />
      </button>
      {#if showChangePassword}
        <form
          onsubmit={(e) => {
            e.preventDefault();
            handleChangePassword();
          }}
          class="px-4 py-4 space-y-3"
        >
          <p class="text-xs text-muted-foreground">
            {m.profile_change_password_hint()}
          </p>
          <div class="space-y-1.5">
            <Label for="current-pw" class="text-sm"
              >{m.profile_current_password()}</Label
            >
            <div class="relative">
              <Input
                id="current-pw"
                type={showCurrentPw ? "text" : "password"}
                bind:value={currentPassword}
                placeholder={m.profile_current_password_placeholder()}
                required
                class="pr-10"
              />
              <button
                aria-label={m.common_toggle_password()}
                type="button"
                class="absolute right-0 top-0 h-full px-3 text-muted-foreground hover:text-foreground transition-colors"
                onclick={() => (showCurrentPw = !showCurrentPw)}
                tabindex={-1}
              >
                {#if showCurrentPw}
                  <EyeOff size={16} />
                {:else}
                  <Eye size={16} />
                {/if}
              </button>
            </div>
          </div>
          <div class="space-y-1.5">
            <Label for="new-pw" class="text-sm"
              >{m.profile_new_password()}</Label
            >
            <div class="relative">
              <Input
                id="new-pw"
                type={showNewPw ? "text" : "password"}
                bind:value={newPassword}
                placeholder={m.profile_new_password_placeholder()}
                required
                class="pr-10"
              />
              <button
                aria-label={m.common_toggle_password()}
                type="button"
                class="absolute right-0 top-0 h-full px-3 text-muted-foreground hover:text-foreground transition-colors"
                onclick={() => (showNewPw = !showNewPw)}
                tabindex={-1}
              >
                {#if showNewPw}
                  <EyeOff size={16} />
                {:else}
                  <Eye size={16} />
                {/if}
              </button>
            </div>
          </div>
          <div class="space-y-1.5">
            <Label for="confirm-pw" class="text-sm"
              >{m.profile_confirm_password()}</Label
            >
            <Input
              id="confirm-pw"
              type="password"
              bind:value={confirmPassword}
              placeholder={m.profile_confirm_password_placeholder()}
              required
            />
          </div>
          {#if apiTokens?.length}
            <div class="flex items-start gap-2.5 py-1">
              <Checkbox
                id="revoke-api-tokens"
                bind:checked={revokeApiTokens}
                aria-describedby="revoke-api-tokens-hint"
                class="mt-0.5 bg-card"
              />
              <div class="space-y-1">
                <Label for="revoke-api-tokens" class="text-sm">
                  {apiTokens.length === 1
                    ? m.profile_password_revoke_token_one()
                    : m.profile_password_revoke_tokens({
                        count: apiTokens.length,
                      })}
                </Label>
                <p
                  id="revoke-api-tokens-hint"
                  class="text-xs text-muted-foreground"
                >
                  {m.profile_password_revoke_tokens_hint()}
                </p>
              </div>
            </div>
          {/if}
          {#if passwordError}
            <p class="text-sm text-red-600">{passwordError}</p>
          {/if}
          <Button
            type="submit"
            disabled={changingPassword || apiTokens === null}
            class="rounded-xl text-sm"
          >
            {changingPassword
              ? m.profile_changing()
              : m.profile_change_password()}
          </Button>
        </form>
      {/if}

      <!-- Divider -->
      <div class="flex justify-center">
        <div class="w-4/5 h-px bg-border" style="transform: scaleY(0.5);"></div>
      </div>

      <ApiTokensSection bind:tokens={apiTokens} load={loadApiTokens} />
    {/if}
  </div>

  <!-- Mobile nav links -->
  <div class="bg-card card-soft rounded-2xl overflow-hidden md:hidden">
    {#each mobileLinks as link, i}
      {#if i > 0}
        <div class="flex justify-center">
          <div
            class="w-4/5 h-px bg-border"
            style="transform: scaleY(0.5);"
          ></div>
        </div>
      {/if}
      <a
        href={link.href}
        class="flex items-center gap-3 px-4 py-3.5 transition-colors hover:bg-secondary/50 active:bg-secondary"
      >
        <link.icon size={20} class="text-muted-foreground shrink-0" />
        <span class="text-sm font-medium flex-1">{link.label}</span>
        <ChevronRight size={16} class="text-muted-foreground/50" />
      </a>
    {/each}
  </div>

  <AboutSection />

  <!-- Logout -->
  <div class="mt-4 bg-card card-soft rounded-2xl overflow-hidden">
    <button
      class="flex items-center gap-3 px-4 py-3.5 w-full text-left text-destructive hover:bg-destructive/5 active:bg-destructive/10 transition-colors"
      onclick={logout}
    >
      <LogOut size={20} class="shrink-0" />
      <span class="text-sm font-medium">{m.profile_logout()}</span>
    </button>
  </div>

  {#if appVersion}
    <p class="mt-6 text-center text-xs text-muted-foreground/60">
      BeePub {appVersion}
    </p>
  {/if}
</div>
