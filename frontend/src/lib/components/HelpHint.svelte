<script lang="ts">
  /**
   * What a setting means, for whoever asks: a question mark beside its
   * name that opens on a tap, and under a mouse by itself. Not for what
   * someone has to know before they go on (what is deleted, who is signed
   * out): that stays on the page, in one sentence.
   */
  import { CircleQuestionMark } from "@lucide/svelte";
  import * as Popover from "#lib/components/ui/popover/index.ts";
  import * as m from "#lib/paraglide/messages.js";

  let { about, text }: { about: string; text: string } = $props();
</script>

<Popover.Root>
  <Popover.Trigger
    type="button"
    openOnHover
    openDelay={150}
    class="-m-2 inline-flex shrink-0 rounded-full p-2 align-middle text-muted-foreground transition-colors hover:text-foreground data-[state=open]:text-foreground"
    aria-label={m.common_help_about({ about })}
  >
    <CircleQuestionMark size={15} />
  </Popover.Trigger>
  <Popover.Content
    side="top"
    collisionPadding={12}
    class="w-auto max-w-72 rounded-xl px-3.5 py-2.5 font-sans text-sm font-normal leading-relaxed"
  >
    {text}
  </Popover.Content>
</Popover.Root>
