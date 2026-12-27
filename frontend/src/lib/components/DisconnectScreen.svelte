<script lang="ts">
  import { CircleArrowUp, CloudOff } from "@lucide/svelte";
  import { switchAppMode } from "#lib/api/client.ts";
  import { Button } from "#lib/components/ui/button/index.ts";
  import { checkServerNow, versionMismatch } from "#lib/services/network.ts";
  import { mismatchHint, mismatchTitle } from "#lib/services/versions.ts";
  import { toastStore } from "#lib/stores/toast.ts";
  import * as m from "#lib/paraglide/messages.js";

  let checking = $state(false);
  let title = $derived(
    $versionMismatch
      ? mismatchTitle($versionMismatch)
      : m.error_server_unreachable(),
  );

  async function retry() {
    checking = true;
    try {
      const ok = await checkServerNow();
      if (!ok) {
        toastStore.error(title);
      }
      // On success isOnline flips and the layout swaps this screen out.
    } finally {
      checking = false;
    }
  }
</script>

<div
  role="status"
  class="min-h-screen flex items-center justify-center px-6"
  style="padding-top: env(safe-area-inset-top, 0px); padding-bottom: env(safe-area-inset-bottom, 0px);"
>
  <div class="w-full max-w-sm text-center">
    <div
      class="w-16 h-16 rounded-2xl bg-muted flex items-center justify-center mx-auto mb-4"
    >
      {#if $versionMismatch}
        <CircleArrowUp size={28} class="text-muted-foreground" />
      {:else}
        <CloudOff size={28} class="text-muted-foreground" />
      {/if}
    </div>
    <h1 class="text-lg font-semibold mb-1">{title}</h1>
    <p class="text-sm text-muted-foreground mb-6">
      {$versionMismatch ? mismatchHint($versionMismatch) : m.disconnect_hint()}
    </p>
    <div class="space-y-2">
      <Button
        class="w-full rounded-xl h-11"
        disabled={checking}
        onclick={retry}
      >
        {#if checking}
          {m.home_offline_checking()}
        {:else if $versionMismatch}
          {m.version_check_again()}
        {:else}
          {m.home_offline_retry()}
        {/if}
      </Button>
      <Button
        variant="outline"
        class="w-full rounded-xl h-11"
        onclick={() => switchAppMode("local")}
      >
        {m.mode_use_local()}
      </Button>
    </div>
  </div>
</div>
