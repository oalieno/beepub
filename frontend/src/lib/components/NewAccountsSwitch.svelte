<script lang="ts">
  /**
   * Whether accounts made from now on start out seeing a library: in every
   * dialog that makes one (created here, or linked from Calibre) and where
   * it is edited. `help` says what the choice does there.
   */
  import HelpHint from "#lib/components/HelpHint.svelte";
  import { Label } from "#lib/components/ui/label/index.ts";
  import { Switch } from "#lib/components/ui/switch/index.ts";
  import * as m from "#lib/paraglide/messages.js";

  let { open = $bindable(), help }: { open: boolean; help: string } = $props();
  const id = $props.id();
</script>

<div class="flex items-center gap-3">
  <div class="flex flex-1 items-center gap-1.5">
    <Label for={id} class="text-sm font-medium text-foreground">
      {m.library_new_accounts()}
    </Label>
    <HelpHint about={m.library_new_accounts()} text={help} />
  </div>
  <Switch {id} bind:checked={open} />
</div>
