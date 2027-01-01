/**
 * The weeks the reading activity is drawn in: Monday first, seven dates
 * each, as the server writes them ("2027-01-02") in the reader's own time.
 */

/** How many weeks a phone shows, up to this one. */
export const RECENT_WEEKS = 16;

export function dateKey(day: Date): string {
  const month = String(day.getMonth() + 1).padStart(2, "0");
  const date = String(day.getDate()).padStart(2, "0");
  return `${day.getFullYear()}-${month}-${date}`;
}

/** The Monday of a day's week, `weeks` weeks later. */
function monday(day: Date, weeks = 0): Date {
  const sinceMonday = (day.getDay() + 6) % 7;
  return new Date(
    day.getFullYear(),
    day.getMonth(),
    day.getDate() - sinceMonday + weeks * 7,
  );
}

/** The dates of the week a day is in. */
export function weekOf(day: Date, weeks = 0): string[] {
  const start = monday(day, weeks);
  return Array.from({ length: 7 }, (_, i) =>
    dateKey(
      new Date(start.getFullYear(), start.getMonth(), start.getDate() + i),
    ),
  );
}

/** A whole year; days of the years beside it are null. */
export function yearWeeks(year: number): (string | null)[][] {
  const jan1 = new Date(year, 0, 1);
  const weeks: (string | null)[][] = [];
  for (let w = 0; monday(jan1, w).getFullYear() <= year; w++) {
    weeks.push(
      weekOf(jan1, w).map((date) =>
        date.startsWith(`${year}-`) ? date : null,
      ),
    );
  }
  return weeks;
}

/** The last weeks up to this one. In January most are of the year before. */
export function recentWeeks(today: Date, count = RECENT_WEEKS): string[][] {
  return Array.from({ length: count }, (_, i) => weekOf(today, i - count + 1));
}

/** The years whose reading the recent weeks show, the earlier one first. */
export function recentYears(today: Date): number[] {
  const first = monday(today, 1 - RECENT_WEEKS).getFullYear();
  const now = today.getFullYear();
  return first === now ? [now] : [first, now];
}
