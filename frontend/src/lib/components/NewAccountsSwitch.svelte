<script lang="ts">
  /**
   * Whether accounts made from now on start out seeing a library: in every
   * dialog that makes one (created here, or linked from Calibre) and where
   * it is edited. `help` says what the choice does there.
   */
  import { Switch } from "#lib/components/ui/switch/index.ts";
  import * as m from "#lib/paraglide/messages.js";

  let { open = $bindable(), help }: { open: boolean; help: string } = $props();
</script>

<label class="flex items-center gap-3">
  <span class="flex-1">
    <span class="block text-sm font-medium text-foreground"
      >{m.library_new_accounts()}</span
    >
    <span class="block text-xs text-muted-foreground mt-0.5">{help}</span>
  </span>
  <Switch bind:checked={open} aria-label={m.library_new_accounts()} />
</label>
