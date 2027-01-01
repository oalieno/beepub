import { describe, expect, it } from "vitest";
import {
  RECENT_WEEKS,
  recentWeeks,
  recentYears,
  weekOf,
  yearWeeks,
} from "./readingWeeks.ts";

describe("recentWeeks", () => {
  it("is as many weeks on the first days of a year as on any other", () => {
    for (const today of [
      new Date(2027, 0, 1),
      new Date(2027, 0, 2),
      new Date(2027, 5, 15),
      new Date(2026, 11, 31),
    ]) {
      const weeks = recentWeeks(today);
      expect(weeks).toHaveLength(RECENT_WEEKS);
      expect(weeks.every((week) => week.length === 7)).toBe(true);
    }
  });

  it("goes back into the year before, without a gap", () => {
    const weeks = recentWeeks(new Date(2027, 0, 2, 23, 59));
    expect(weeks.at(-1)).toEqual([
      "2026-12-28",
      "2026-12-29",
      "2026-12-30",
      "2026-12-31",
      "2027-01-01",
      "2027-01-02",
      "2027-01-03",
    ]);
    expect(weeks[0][0]).toBe("2026-09-14");
    expect(new Set(weeks.flat()).size).toBe(RECENT_WEEKS * 7);
  });
});

describe("recentYears", () => {
  it("asks for the year before only while the weeks reach it", () => {
    expect(recentYears(new Date(2027, 0, 2))).toEqual([2026, 2027]);
    // The first of the 16 weeks starts on 28 December, then on 4 January.
    expect(recentYears(new Date(2027, 3, 18))).toEqual([2026, 2027]);
    expect(recentYears(new Date(2027, 3, 19))).toEqual([2027]);
    expect(recentYears(new Date(2027, 11, 31))).toEqual([2027]);
  });
});

describe("weekOf", () => {
  it("starts on Monday, also for a Sunday", () => {
    expect(weekOf(new Date(2027, 0, 3))[0]).toBe("2026-12-28");
    expect(weekOf(new Date(2027, 0, 4))[0]).toBe("2027-01-04");
  });
});

describe("yearWeeks", () => {
  it("has every day of the year once and no other", () => {
    // 2040 is a leap year that starts on a Sunday: 54 weeks.
    for (const [year, days] of [
      [2026, 365],
      [2027, 365],
      [2028, 366],
      [2040, 366],
    ]) {
      const dates = yearWeeks(year)
        .flat()
        .filter((date) => date !== null);
      expect(dates).toHaveLength(days);
      expect(dates[0]).toBe(`${year}-01-01`);
      expect(dates.at(-1)).toBe(`${year}-12-31`);
    }
  });
});
