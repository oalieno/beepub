<script lang="ts">
  import { ExternalLink, LifeBuoy, ShieldCheck } from "@lucide/svelte";
  import { isNative } from "#lib/platform.ts";
  import * as m from "#lib/paraglide/messages.js";
  import { getLocale } from "#lib/paraglide/runtime.js";

  // The App Store wants the privacy policy reachable inside the app. Only
  // there: on the web, the site is its operator's, and so is the policy.
  const site = `https://beepub.app${getLocale() === "en" ? "" : "/zh-tw"}`;
  const links = [
    { href: `${site}/support/`, label: m.about_support, icon: LifeBuoy },
    { href: `${site}/privacy/`, label: m.about_privacy, icon: ShieldCheck },
  ];
</script>

{#if isNative()}
  <div class="mt-4 bg-card card-soft rounded-2xl overflow-hidden">
    {#each links as link, i}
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
        target="_blank"
        rel="noopener noreferrer"
        class="flex items-center gap-3 px-4 py-3.5 transition-colors hover:bg-secondary/50 active:bg-secondary"
      >
        <link.icon size={20} class="text-muted-foreground shrink-0" />
        <span class="text-sm font-medium flex-1">{link.label()}</span>
        <ExternalLink size={16} class="text-muted-foreground/50" />
      </a>
    {/each}
  </div>
{/if}
