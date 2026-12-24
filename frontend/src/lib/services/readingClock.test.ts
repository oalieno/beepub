import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

type Clock = typeof import("./readingClock");
let clock: Clock;

beforeEach(async () => {
  vi.useFakeTimers();
  vi.resetModules();
  clock = await import("./readingClock");
});
afterEach(() => vi.useRealTimers());

const after = (seconds: number) => vi.advanceTimersByTime(seconds * 1000);

describe("the reading clock", () => {
  it("counts the first page from the opening, and every page whole", () => {
    clock.openReading();
    after(50);
    expect(clock.turnReading()).toBe(50_000);
    after(70);
    expect(clock.turnReading()).toBe(70_000);
  });

  it("counts nothing for five minutes without a turn", () => {
    clock.openReading();
    after(300);
    expect(clock.turnReading()).toBe(0);
    after(10);
    expect(clock.turnReading()).toBe(10_000);
  });

  it("does not count the time between two books", () => {
    clock.openReading();
    after(10);
    clock.turnReading();
    clock.closeReading();
    after(60);
    expect(clock.turnReading()).toBe(0);
    after(60);
    clock.openReading();
    after(5);
    expect(clock.turnReading()).toBe(5_000);
  });

  it("hands seconds out once, keeps the rest of a second, and takes them back", () => {
    clock.addUnsent(1_600);
    expect(clock.takeSeconds()).toBe(1);
    expect(clock.takeSeconds()).toBe(0);
    clock.putBackSeconds(1);
    clock.addUnsent(500);
    expect(clock.takeSeconds()).toBe(2);
  });
});
