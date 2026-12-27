<script lang="ts">
  import { onMount } from "svelte";
  import { Trash2 } from "@lucide/svelte";
  import { outboundApi } from "#lib/api/outbound.ts";
  import { toastStore } from "#lib/stores/toast.ts";
  import type { BlockedHost, OutboundAccess } from "#lib/types.ts";
  import { Button } from "#lib/components/ui/button/index.ts";
  import { Input } from "#lib/components/ui/input/index.ts";
  import { Label } from "#lib/components/ui/label/index.ts";
  import * as Card from "#lib/components/ui/card/index.ts";
  import * as m from "#lib/paraglide/messages.js";
  import HelpHint from "#lib/components/HelpHint.svelte";

  // Applies at once, unlike the rest of the page: each entry is its own
  // decision, and one is often made from the list of what was blocked.
  let access = $state<OutboundAccess | null>(null);
  let entry = $state("");
  let problem = $state("");
  let busy = $state(false);

  async function change(work: () => Promise<OutboundAccess>): Promise<boolean> {
    if (busy) return false;
    busy = true;
    problem = "";
    try {
      access = await work();
      return true;
    } catch (e) {
      problem = (e as Error).message;
      return false;
    } finally {
      busy = false;
    }
  }

  async function add(e: SubmitEvent) {
    e.preventDefault();
    const typed = entry.trim();
    if (typed && (await change(() => outboundApi.allow(typed)))) entry = "";
  }

  const REASONS = {
    private: m.private_network_reason_private,
    never: m.private_network_reason_never,
    plain: m.private_network_reason_plain,
  };

  function wantedBy(host: BlockedHost): string {
    return host.wanted_by
      .map(({ kind, name }) =>
        kind === "cover"
          ? m.private_network_wanted_cover()
          : kind === "catalog"
            ? m.private_network_wanted_catalog({ name: name ?? "" })
            : m.private_network_wanted_source({ name: name ?? "" }),
      )
      .join(", ");
  }

  onMount(async () => {
    try {
      access = await outboundApi.get();
    } catch (e) {
      toastStore.error((e as Error).message);
    }
    // (The card was not there yet when the page was opened at it.)
    if (location.hash === "#private-network")
      document.getElementById("private-network")?.scrollIntoView();
  });
</script>

<Card.Root id="private-network" class="scroll-mt-20">
  <Card.Header>
    <Card.Title class="flex items-center gap-1.5">
      {m.private_network()}
      <HelpHint about={m.private_network()} text={m.private_network_help()} />
    </Card.Title>
    <Card.Description>{m.private_network_desc()}</Card.Description>
  </Card.Header>
  <Card.Content class="space-y-5">
    <form onsubmit={add} class="max-w-md space-y-1.5">
      <Label for="private-network-entry">{m.private_network_entry()}</Label>
      <div class="flex gap-2">
        <Input
          id="private-network-entry"
          bind:value={entry}
          placeholder={m.private_network_placeholder()}
          autocapitalize="none"
          autocomplete="off"
          autocorrect="off"
          spellcheck={false}
          aria-invalid={!!problem}
          aria-describedby={problem ? "private-network-problem" : undefined}
        />
        <Button
          type="submit"
          variant="outline"
          class="shrink-0"
          disabled={busy || !entry.trim()}
        >
          {m.private_network_add()}
        </Button>
      </div>
      {#if problem}
        <p id="private-network-problem" class="text-sm text-destructive">
          {problem}
        </p>
      {/if}
    </form>

    {#if access}
      {#if access.allowed.length === 0}
        <p class="text-sm text-muted-foreground">{m.private_network_none()}</p>
      {:else}
        <ul class="max-w-md divide-y divide-border">
          {#each access.allowed as allowed (allowed)}
            <li class="flex items-center justify-between gap-3 py-1.5 text-sm">
              <span class="min-w-0 break-all text-foreground">{allowed}</span>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                disabled={busy}
                aria-label={m.private_network_remove({ entry: allowed })}
                onclick={() => change(() => outboundApi.remove(allowed))}
              >
                <Trash2 size={15} />
              </Button>
            </li>
          {/each}
        </ul>
      {/if}

      <div class="border-t border-border/40 pt-4">
        <h3 class="font-sans text-sm font-medium text-foreground">
          {m.private_network_blocked()}
        </h3>
        {#if access.blocked.length === 0}
          <p class="mt-1 text-sm text-muted-foreground">
            {m.private_network_blocked_none()}
          </p>
        {:else}
          <ul class="divide-y divide-border">
            {#each access.blocked as host (host.host)}
              <li class="flex flex-wrap items-center gap-x-4 gap-y-2 py-2.5">
                <div class="min-w-0 flex-1 basis-56">
                  <p class="break-all text-sm text-foreground">{host.host}</p>
                  <p class="mt-0.5 text-xs text-muted-foreground">
                    {REASONS[host.reason]()}{host.addresses.length > 0 &&
                    host.reason !== "plain"
                      ? ` (${host.addresses.join(", ")})`
                      : ""}
                  </p>
                  <p class="mt-0.5 text-xs text-muted-foreground">
                    {wantedBy(host)} · {new Date(host.at).toLocaleString()}
                  </p>
                </div>
                {#if host.reason !== "never"}
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    disabled={busy}
                    onclick={() => change(() => outboundApi.allow(host.host))}
                  >
                    {m.private_network_allow({ host: host.host })}
                  </Button>
                {/if}
              </li>
            {/each}
          </ul>
        {/if}
      </div>
    {/if}
  </Card.Content>
</Card.Root>
