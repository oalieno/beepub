<script lang="ts">
  import { Flame, Check, Pencil, Target, Minus, Plus } from "@lucide/svelte";
  import * as Popover from "#lib/components/ui/popover/index.ts";
  import * as m from "#lib/paraglide/messages.js";
  import { getLocale } from "#lib/paraglide/runtime.js";
  import type { ReadingStats } from "#lib/types.ts";

  let {
    stats,
    readingActivity = [],
    onGoalUpdate,
  }: {
    stats: ReadingStats;
    readingActivity?: { date: string; seconds: number }[];
    onGoalUpdate: (goalSeconds: number | null) => Promise<void>;
  } = $props();

  let goalOpen = $state(false);
  let saving = $state(false);

  let goalMinutes = $derived(
    stats.goal_seconds != null ? Math.floor(stats.goal_seconds / 60) : null,
  );
  let progressPercent = $derived(
    stats.goal_seconds != null && stats.goal_seconds > 0
      ? Math.min(
          100,
          Math.round((stats.today_seconds / stats.goal_seconds) * 100),
        )
      : null,
  );
  let goalMet = $derived(progressPercent != null && progressPercent >= 100);

  const weekdayFormat = new Intl.DateTimeFormat(getLocale(), {
    weekday: "narrow",
  });

  let weekDays = $derived.by(() => {
    const activityMap = new Map<string, number>();
    for (const d of readingActivity) activityMap.set(d.date, d.seconds);

    const today = new Date();
    const todayDow = (today.getDay() + 6) % 7; // Mon=0
    const todayStr = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;
    const days: {
      label: string;
      date: string;
      hasReading: boolean;
      isToday: boolean;
    }[] = [];

    for (let i = 0; i < 7; i++) {
      const d = new Date(today);
      d.setDate(today.getDate() - todayDow + i);
      const dateStr = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
      days.push({
        label: weekdayFormat.format(d),
        date: dateStr,
        hasReading: (activityMap.get(dateStr) ?? 0) > 0,
        isToday: dateStr === todayStr,
      });
    }
    return days;
  });

  const STEP_VALUES = [5, 10, 15, 20, 30];

  let pendingMinutes = $state(15);

  // Sync pendingMinutes when popover opens
  $effect(() => {
    if (goalOpen) {
      pendingMinutes = goalMinutes ?? 15;
    }
  });

  async function setGoal(minutes: number | null) {
    saving = true;
    try {
      await onGoalUpdate(minutes != null ? minutes * 60 : null);
      goalOpen = false;
    } finally {
      saving = false;
    }
  }

  function stepGoal(delta: number) {
    const current = pendingMinutes;
    if (current > 30 || (current === 30 && delta > 0)) {
      pendingMinutes = Math.min(Math.max(current + delta * 15, 30), 480);
    } else if (delta > 0) {
      const next = STEP_VALUES.find((p) => p > current);
      pendingMinutes = next ?? 30;
    } else {
      const prev = [...STEP_VALUES].reverse().find((p) => p < current);
      pendingMinutes = prev ?? 5;
    }
  }

  function formatGoalDisplay(mins: number): string {
    if (mins >= 60) {
      const hours = Math.floor(mins / 60);
      const rest = mins % 60;
      return rest > 0
        ? m.time_hours_minutes({
            hours: String(hours),
            minutes: String(rest),
          })
        : m.time_hours({ hours: String(hours) });
    }
    return m.time_minutes({ minutes: String(mins) });
  }

  function formatTime(seconds: number): string {
    const hours = Math.floor(seconds / 3600);
    const minutes = Math.floor((seconds % 3600) / 60);
    if (hours > 0)
      return m.time_hours_minutes({
        hours: String(hours),
        minutes: String(minutes),
      });
    return m.time_minutes({ minutes: String(minutes) });
  }
</script>

<div class="group flex flex-col sm:flex-row sm:items-center gap-4">
  <!-- Left: Streak + Today -->
  <div class="flex min-w-0 items-center gap-3 sm:gap-5">
    <!-- Streak -->
    <div class="flex shrink-0 items-center gap-2.5">
      <div
        class="flex items-center justify-center size-10 rounded-xl {stats.current_streak >
        0
          ? 'bg-orange-500/15 text-orange-500'
          : 'bg-muted text-muted-foreground'}"
      >
        <Flame size={20} />
      </div>
      <div>
        <p class="text-2xl font-bold leading-none text-foreground">
          {stats.current_streak}
        </p>
        <p class="text-xs text-muted-foreground mt-0.5 whitespace-nowrap">
          {m.streak_days({ count: String(stats.current_streak) })}
        </p>
      </div>
    </div>

    <!-- Divider -->
    <div class="w-px h-10 shrink-0 bg-border"></div>

    <!-- Today's reading + inline goal. On a narrow phone this side gives
         way: the bar shortens, and a long time drops the goal below it. -->
    <div class="min-w-0">
      <div class="flex flex-wrap items-baseline gap-x-1.5 gap-y-1">
        <p
          class="text-2xl font-bold leading-none text-foreground break-keep text-balance"
        >
          {formatTime(stats.today_seconds)}
        </p>
        <Popover.Root bind:open={goalOpen}>
          <Popover.Trigger>
            {#snippet child({ props })}
              {#if goalMinutes != null}
                <button
                  {...props}
                  class="text-xs text-muted-foreground hover:text-foreground transition-colors inline-flex items-center gap-0.5 whitespace-nowrap cursor-pointer rounded px-1 -mx-1 hover:bg-muted"
                >
                  / {formatGoalDisplay(goalMinutes)}
                  <Pencil
                    size={10}
                    class="can-hover:opacity-0 can-hover:group-hover:opacity-100 transition-opacity"
                  />
                </button>
              {:else}
                <button
                  {...props}
                  class="text-xs text-muted-foreground/60 hover:text-muted-foreground transition-colors inline-flex items-center gap-1 cursor-pointer rounded px-1 -mx-1 hover:bg-muted"
                >
                  <Target size={12} />
                  {m.streak_set_goal()}
                </button>
              {/if}
            {/snippet}
          </Popover.Trigger>
          <Popover.Content class="w-56 p-0 overflow-hidden" align="start">
            <!-- Stepper -->
            <div class="px-5 pt-5 pb-4">
              <p class="text-xs text-muted-foreground text-center mb-3">
                {m.streak_daily_goal()}
              </p>
              <div class="flex items-center justify-center gap-4">
                <button
                  aria-label={m.streak_decrease_goal()}
                  class="size-8 rounded-full bg-secondary hover:bg-secondary/70 text-secondary-foreground flex items-center justify-center transition-colors cursor-pointer disabled:opacity-30"
                  onclick={() => stepGoal(-1)}
                  disabled={saving || pendingMinutes <= 1}
                >
                  <Minus size={14} />
                </button>
                <span
                  class="text-2xl font-bold text-foreground tabular-nums min-w-[5ch] text-center whitespace-nowrap"
                >
                  {formatGoalDisplay(pendingMinutes)}
                </span>
                <button
                  aria-label={m.streak_increase_goal()}
                  class="size-8 rounded-full bg-secondary hover:bg-secondary/70 text-secondary-foreground flex items-center justify-center transition-colors cursor-pointer disabled:opacity-30"
                  onclick={() => stepGoal(1)}
                  disabled={saving || pendingMinutes >= 480}
                >
                  <Plus size={14} />
                </button>
              </div>
            </div>

            <!-- Actions -->
            <div class="px-5 pb-4 flex flex-col gap-1.5">
              <button
                class="w-full h-9 rounded-lg text-sm font-medium bg-primary text-primary-foreground hover:bg-primary/90 transition-colors cursor-pointer disabled:opacity-50"
                onclick={() => setGoal(pendingMinutes)}
                disabled={saving || pendingMinutes === goalMinutes}
              >
                {goalMinutes != null
                  ? m.streak_update_goal()
                  : m.streak_set_goal_button()}
              </button>
              {#if goalMinutes != null}
                <button
                  class="w-full h-9 rounded-lg text-sm text-muted-foreground hover:text-destructive hover:bg-destructive/5 transition-colors cursor-pointer"
                  onclick={() => setGoal(null)}
                  disabled={saving}
                >
                  {m.streak_remove_goal()}
                </button>
              {/if}
            </div>
          </Popover.Content>
        </Popover.Root>
      </div>
      {#if goalMinutes != null && progressPercent != null}
        <!-- The whole row opens the goal editor — the pencil alone is a
             sub-20pt tap target. -->
        <button
          class="flex max-w-full items-center gap-2 mt-1 cursor-pointer rounded px-1 -mx-1 hover:bg-muted transition-colors"
          aria-label={m.streak_daily_goal()}
          onclick={() => (goalOpen = true)}
        >
          <span class="shrink-0 text-xs text-muted-foreground"
            >{m.streak_today()}</span
          >
          <div
            class="h-1.5 w-20 min-w-0 rounded-full bg-muted-foreground/15 overflow-hidden"
          >
            <div
              class="h-full rounded-full transition-all duration-300 {goalMet
                ? 'bg-primary'
                : 'bg-primary/70'}"
              style="width: {progressPercent}%"
            ></div>
          </div>
          <span class="shrink-0 text-xs text-muted-foreground"
            >{progressPercent}%</span
          >
        </button>
      {:else if goalMinutes == null}
        <p class="text-xs text-muted-foreground mt-0.5">{m.streak_today()}</p>
      {/if}
    </div>
  </div>

  <!-- Right: Week indicator -->
  <div class="sm:ml-auto flex shrink-0 items-center">
    <div class="flex items-center gap-2">
      {#each weekDays as day}
        <div
          class="flex flex-col items-center gap-1"
          title="{day.date}: {day.hasReading
            ? m.streak_day_read()
            : m.heatmap_no_reading()}"
        >
          <span
            class="text-[10px] leading-none {day.isToday
              ? 'text-foreground font-semibold'
              : 'text-muted-foreground'}">{day.label}</span
          >
          <div
            class="size-5 rounded-full flex items-center justify-center {day.hasReading
              ? 'bg-primary text-primary-foreground'
              : 'bg-muted'}"
          >
            {#if day.hasReading}
              <Check size={10} strokeWidth={3} />
            {/if}
          </div>
        </div>
      {/each}
    </div>
  </div>
</div>
