<script lang="ts">
  import { onMount } from "svelte";
  import * as m from "#lib/paraglide/messages.js";
  import {
    RECENT_WEEKS,
    dateKey,
    recentWeeks,
    yearWeeks,
  } from "#lib/readingWeeks.ts";

  let {
    data = [],
    year,
  }: {
    /** The year's reading, and what the recent weeks show of the year before. */
    data: { date: string; seconds: number }[];
    year: number;
  } = $props();

  // On phones the 53-column year grid is ~750px wide — it either clips or
  // buries "now" behind a scroll hunt. Default to the trailing weeks there,
  // with a toggle to expand to the full year.
  let isNarrow = $state(false);
  let expanded = $state(false);
  let scrollEl: HTMLDivElement | undefined = $state();

  onMount(() => {
    const mq = window.matchMedia("(max-width: 640px)");
    isNarrow = mq.matches;
    const onChange = (e: MediaQueryListEvent) => (isNarrow = e.matches);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  });

  let compact = $derived(isNarrow && !expanded);

  $effect(() => {
    // Expanding reveals the whole year; bring the week containing today
    // to the right edge. scrollWidth would land on the year's empty
    // future tail instead of "now".
    if (expanded && scrollEl) {
      const frac = (endWeekIndex + 1) / weeks.length;
      scrollEl.scrollLeft = Math.max(
        0,
        scrollEl.scrollWidth * frac - scrollEl.clientWidth,
      );
    }
  });

  const LEVELS = [
    "var(--hm-1)",
    "var(--hm-2)",
    "var(--hm-3)",
    "var(--hm-4)",
    "var(--hm-5)",
  ];

  let secondsMap = $derived.by(() => {
    const map = new Map<string, number>();
    for (const d of data) map.set(d.date, d.seconds);
    return map;
  });

  function getLevel(seconds: number): number {
    if (seconds === 0) return -1;
    const ratio = seconds / maxSeconds;
    if (ratio <= 0.2) return 0;
    if (ratio <= 0.4) return 1;
    if (ratio <= 0.6) return 2;
    if (ratio <= 0.8) return 3;
    return 4;
  }

  const today = new Date();

  let weeks = $derived(yearWeeks(year));

  // The week containing today; falls back to the year's last week when
  // viewing a past year.
  let endWeekIndex = $derived.by(() => {
    const idx = weeks.findIndex((week) => week.includes(dateKey(today)));
    return idx === -1 ? weeks.length - 1 : idx;
  });

  // Not a slice of the year: in January that is one week, and one column
  // takes the whole width.
  let visibleWeeks = $derived(
    compact
      ? recentWeeks(
          today.getFullYear() === year ? today : new Date(year, 11, 31),
        )
      : weeks,
  );

  let yearData = $derived(data.filter((d) => d.date.startsWith(`${year}-`)));

  let maxSeconds = $derived(
    Math.max(
      1,
      ...yearData.map((d) => d.seconds),
      ...visibleWeeks.flat().map((date) => secondsMap.get(date ?? "") ?? 0),
    ),
  );

  let totalSeconds = $derived(yearData.reduce((sum, d) => sum + d.seconds, 0));
  let totalHours = $derived(Math.floor(totalSeconds / 3600));
  let remainingMinutes = $derived(Math.floor((totalSeconds % 3600) / 60));

  function formatTooltip(date: string, seconds: number): string {
    if (seconds === 0) return `${date}: ${m.heatmap_no_reading()}`;
    const h = Math.floor(seconds / 3600);
    const min = Math.floor((seconds % 3600) / 60);
    const timeStr =
      h > 0
        ? m.time_hours_minutes({ hours: String(h), minutes: String(min) })
        : m.time_minutes({ minutes: String(min) });
    return `${date}: ${timeStr}`;
  }
</script>

<div
  style="
    --hm-1: color-mix(in srgb, var(--primary) 20%, transparent);
    --hm-2: color-mix(in srgb, var(--primary) 40%, transparent);
    --hm-3: color-mix(in srgb, var(--primary) 60%, transparent);
    --hm-4: color-mix(in srgb, var(--primary) 80%, transparent);
    --hm-5: var(--primary);
  "
>
  <div class="mb-4 flex flex-wrap items-baseline gap-x-3 gap-y-1">
    <h3 class="text-lg font-semibold text-foreground">
      {m.heatmap_title({ year: String(year) })}
    </h3>
    <span class="text-sm text-muted-foreground">
      {#if totalHours > 0}
        {m.heatmap_total_time({
          hours: String(totalHours),
          minutes: String(remainingMinutes),
        })}
      {:else}
        {m.heatmap_total_minutes({ minutes: String(remainingMinutes) })}
      {/if}
    </span>
  </div>

  <div
    class="max-w-full overflow-x-auto scrollbar-thin pb-2"
    bind:this={scrollEl}
  >
    <div
      class="grid w-full min-w-max gap-[3px]"
      style="grid-template-columns: repeat({visibleWeeks.length}, minmax(11px, 1fr)); grid-template-rows: repeat(7, minmax(11px, 1fr));"
    >
      {#each { length: 7 } as _, dayIndex}
        {#each visibleWeeks as week}
          {@const date = week[dayIndex]}
          {#if date === null}
            <div class="w-full aspect-square"></div>
          {:else}
            {@const seconds = secondsMap.get(date) ?? 0}
            {@const level = getLevel(seconds)}
            <div
              class="w-full aspect-square rounded-[2px]"
              style="background: {level >= 0 ? LEVELS[level] : 'var(--muted)'}"
              title={formatTooltip(date, seconds)}
            ></div>
          {/if}
        {/each}
      {/each}
    </div>
  </div>

  <div
    class="mt-1 flex flex-wrap items-center justify-between gap-1.5 text-xs text-muted-foreground"
  >
    {#if isNarrow}
      <button
        class="text-primary underline underline-offset-4 hover:opacity-80 transition-opacity"
        onclick={() => (expanded = !expanded)}
      >
        {expanded
          ? m.heatmap_show_recent({ count: String(RECENT_WEEKS) })
          : m.heatmap_show_year()}
      </button>
    {:else}
      <span></span>
    {/if}
    <div class="flex items-center gap-1.5">
      <span>{m.heatmap_less()}</span>
      <div
        class="size-[11px] rounded-[2px]"
        style="background: var(--muted)"
      ></div>
      {#each LEVELS as color}
        <div
          class="size-[11px] rounded-[2px]"
          style="background: {color}"
        ></div>
      {/each}
      <span>{m.heatmap_more()}</span>
    </div>
  </div>
</div>
