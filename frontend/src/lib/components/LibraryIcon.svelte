<script lang="ts">
  /**
   * A library in a list an admin sees: a lock in place of the books where
   * the library is closed to new accounts.
   */
  import { Library, Lock } from "@lucide/svelte";
  import * as m from "#lib/paraglide/messages.js";

  let {
    closed = false,
    size = 16,
    class: className = "",
  }: { closed?: boolean; size?: number; class?: string } = $props();
</script>

{#if closed}
  <span
    class="shrink-0 {className}"
    role="img"
    title={m.library_closed_to_new_accounts()}
    aria-label={m.library_closed_to_new_accounts()}
  >
    <Lock {size} />
  </span>
{:else}
  <Library {size} class="shrink-0 {className}" />
{/if}
