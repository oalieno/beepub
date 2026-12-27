<script lang="ts">
  import { ShieldAlert } from "@lucide/svelte";
  import { authStore } from "#lib/stores/auth.ts";
  import { blockedMessage, type BlockedConnection } from "#lib/api/errors.ts";
  import { UserRole } from "#lib/types.ts";
  import * as m from "#lib/paraglide/messages.js";

  // What the server did not connect to, and so could not ask: said where
  // the answer would have been. `label` names the source it was for.
  let { blocked }: { blocked: (BlockedConnection & { label?: string })[] } =
    $props();
  const isAdmin = $derived($authStore.user?.role === UserRole.Admin);
</script>

{#if blocked.length > 0}
  <div
    class="flex gap-2.5 rounded-xl bg-primary/10 p-3 text-sm text-foreground"
    role="alert"
  >
    <ShieldAlert size={16} class="mt-0.5 shrink-0 text-primary" />
    <div class="min-w-0 space-y-1">
      {#each blocked as item (`${item.label} ${item.host}`)}
        <p class="break-words">
          {#if item.label}
            <span class="font-medium">
              {m.private_network_sources_blocked({ label: item.label })}
            </span>
          {/if}
          {blockedMessage(item)}
        </p>
      {/each}
      {#if isAdmin}
        <a
          href="/admin/settings#private-network"
          class="inline-block font-medium text-primary hover:underline"
        >
          {m.private_network_open()}
        </a>
      {/if}
    </div>
  </div>
{/if}
